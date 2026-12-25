#!/usr/bin/env python3
"""
Data Loading Script (Astra DB Auto-Vectorize)

1. Prepare a list of URLs by parsing the watsonx Orchestrate ADK docs site map + a list of IBM Developer tutorials about watsonx Orchestrate.
2. Crawl the URLs
3. Parse the HTML with BeautifulSoup
4. Locate the main "content" of the HTML using an appropriate selector based on the URL
5. Convert the HTML to markdown
6. Find the link (`<a href="...">`) tags in the content and collect the URL. These 'edges' are stored as meta-data on each document
7. Split the text into chunks
8. Load the documents into Astra DB (embeddings are generated automatically server-side via Astra Vectorize)
"""

import asyncio
import os
import time
from typing import AsyncIterator, Iterable
from urllib.parse import urljoin, urlparse

import aiohttp
from bs4 import BeautifulSoup
from dotenv import load_dotenv
from langchain_astradb import AstraDBVectorStore
from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter
from markdownify import markdownify as md
import requests
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service

load_dotenv()

ASTRA_DB_API_ENDPOINT = os.getenv("ASTRA_DB_API_ENDPOINT")
ASTRA_DB_APPLICATION_TOKEN = os.getenv("ASTRA_DB_APPLICATION_TOKEN")
ASTRA_DB_COLLECTION = os.getenv("ASTRA_DB_COLLECTION")
CHROME_DRIVER_PATH = os.getenv("CHROME_DRIVER_PATH")

# Crawl watsonx Orchestrate ADK sitemap restricted to the tools section
SITEMAPS = [
    "https://developer.watson-orchestrate.ibm.com/sitemap.xml"
]

# URL prefix filter for demo: only crawl the tools overview page and its sub-links. Without this filter, crawling would take a long time.
SITEMAP_URL_PREFIX = "https://developer.watson-orchestrate.ibm.com/tools/"

# List of IBM Developer tutorials
IBM_DEVELOPER_URLS = [
    "https://developer.ibm.com/tutorials/agentic-workflows-watsonx-orchestrate-no-code",
    "https://developer.ibm.com/tutorials/agentic-rag-watsonx-orchestrate-astradb",
    "https://developer.ibm.com/tutorials/getting-started-with-watsonx-orchestrate",
    "https://developer.ibm.com/tutorials/local-ai-agent-workflow-mcp-watsonx-orchestrate",
    "https://developer.ibm.com/tutorials/develop-langflow-tools-watsonx-orchestrate-granite",
    "https://developer.ibm.com/tutorials/build-mcp-tools-mcp-gateway-watsonx-orchestrate-agents",
    "https://developer.ibm.com/learningpaths/get-started-watsonx-orchestrate",
    "https://developer.ibm.com/tutorials/create-maximo-agent-watsonx-orchestrate",
    "https://developer.ibm.com/tutorials/ai-agents-llms-watsonx-orchestrate-ai-gateway",
    "https://developer.ibm.com/tutorials/connect-mcp-tools-watsonx-orchestrate-adk",
    "https://developer.ibm.com/tutorials/agentsops-telemetry-langfuse-watsonx-orchestrate",
    "https://developer.ibm.com/tutorials/integrate-watsonx-orchestrate-agents-custom-ui",
    "https://developer.ibm.com/tutorials/develop-agents-no-code-watsonx-orchestrate",
    "https://developer.ibm.com/articles/ai-financial-app-eu-act",
    "https://developer.ibm.com/articles/multi-agent-orchestration-watsonx-orchestrate",
    "https://developer.ibm.com/blogs/watsonx-orchestrate-june2025",
    "https://developer.ibm.com/articles/awb-watsonx-enterprise-data-and-ai-platform",
    "https://developer.ibm.com/tutorials/awb-building-decision-automation-skills-with-watsonx-orchestrate",
    "https://developer.ibm.com/articles/awb-enterprise-generative-ai-virtual-assistants-ibm-watsonx",
    "https://developer.ibm.com/tutorials/awb-custom-skills-openapi-watsonx-orchestrate",
    "https://developer.ibm.com/articles/awb-overview-ibm-watsonx-orchestrate",
    "https://developer.ibm.com/articles/use-generative-ai-intelligent-workflow-automation-watsonx",
    "https://developer.ibm.com/tutorials/awb-automate-talent-acquisition-watsonx-orchestrate-aws",
    "https://developer.ibm.com/articles/awb-ibm-watsonx-orchestrate-on-aws",
]

# Create text splitter (NVIDIA Vectorize embedding model has a 512-token maximum limit)
text_splitter = RecursiveCharacterTextSplitter(
    chunk_size=400,
    chunk_overlap=50,
)


def load_pages_from_sitemap(sitemap_url: str, url_prefix: str = None):
    """Fetch and parse URLs from a sitemap XML, optionally filtered by URL prefix."""
    r = requests.get(
        sitemap_url,
        headers={
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:58.0) Gecko/20100101 "
            "Firefox/58.0",
        },
        timeout=30,
    )
    xml = r.text

    soup = BeautifulSoup(xml, features="xml")
    url_tags = soup.find_all("url")
    for url in url_tags:
        loc = url.find("loc")
        if loc:
            page_url = loc.text
            if url_prefix is None or page_url.startswith(url_prefix):
                yield page_url


def extract_links(html_input: BeautifulSoup, url: str) -> list[str]:
    """Build list of href links for provided HTML that start with SITEMAP_URL_PREFIX."""
    links = set()
    for tag in html_input.find_all("a", href=True):
        href = tag["href"]
        href = urljoin(url, href)
        # Because we only crawled a subset of ADK documentation, only add links which have been crawled (i.e. documentation about 'tools')
        if href.startswith(SITEMAP_URL_PREFIX):
            links.add(href)
            print("  Adding link: " + href)
    return list(links)


def select_content(soup: BeautifulSoup, url: str) -> BeautifulSoup:
    """Locate the main content of the HTML according to the URL."""
    hostname = urlparse(url).hostname
    if hostname == "developer.watson-orchestrate.ibm.com":
        return (
            soup.find("div", id="content-container")
            or soup.find("div", id="content-area")
            or soup.find("div", id="content")
            or soup.find("main")
            or soup
        )
    if hostname == "developer.ibm.com":
        return (
            soup.find("section", class_="content-data")
            or soup.find("article")
            or soup.find("main")
            or soup
        )
    return soup


async def load_wxo_html_pages(urls: Iterable[str]) -> AsyncIterator[Document]:
    """Load watsonx Orchestrate documentation URLs via asynchronous HTTP requests."""
    async with aiohttp.ClientSession(
        headers={
            "User-Agent": (
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/141.0.0.0 Safari/537.36"
            )
        }
    ) as session:
        for url in urls:
            try:
                print(f"Crawling page: {url}")
                async with session.get(url, timeout=30) as response:
                    if response.status == 200:
                        html = await response.text()
                        soup = BeautifulSoup(html, "html.parser")
                        soup = select_content(soup, url)
                        if soup is None:
                            continue
                        text = soup.get_text(separator=" ", strip=True)
                        if text:
                            hyperlinks = extract_links(soup, url)
                            chunks = text_splitter.split_text(text)
                            for i, chunk in enumerate(chunks):
                                content = md(chunk)
                                metadata = {
                                    "id": f"chunk{i}_{url}",
                                    "url": url,
                                    "hyperlinks": hyperlinks,
                                }
                                document = Document(page_content=content, metadata=metadata)
                                yield document

            except Exception as e:
                print(f"Failed to load {url}: {e}")


def load_ibm_developer_html_pages(urls: Iterable[str]) -> list[Document]:
    """Load IBM Developer tutorial URLs using Selenium ChromeDriver to handle AJAX/JS."""
    options = Options()
    options.add_argument("--headless")
    options.add_argument("--disable-gpu")
    options.add_argument("--window-size=1920,1080")

    service = Service(CHROME_DRIVER_PATH)
    driver = webdriver.Chrome(service=service, options=options)
    docs = []

    try:
        for url in urls:
            try:
                print(f"Crawling page: {url}")
                driver.get(url)
                time.sleep(5)

                html = driver.page_source
                soup = BeautifulSoup(html, "html.parser")
                soup = select_content(soup, url)
                if soup is None:
                    continue
                text = soup.get_text(separator=" ", strip=True)
                if text:
                    hyperlinks = extract_links(soup, url)
                    chunks = text_splitter.split_text(text)
                    for i, chunk in enumerate(chunks):
                        content = md(chunk)
                        metadata = {
                            "id": f"chunk{i}_{url}",
                            "url": url,
                            "hyperlinks": hyperlinks,
                        }
                        document = Document(page_content=content, metadata=metadata)
                        docs.append(document)

            except Exception as e:
                print(f"Failed to load {url}: {e}")
    finally:
        driver.quit()

    return docs


async def load_and_index_wxo_docs(wxo_urls: list[str], vectorstore: AstraDBVectorStore) -> None:
    """Crawl and index watsonx Orchestrate docs in batches."""
    not_found = 0
    found = 0
    batch_size = 50

    docs = []
    async for doc in load_wxo_html_pages(wxo_urls):
        if doc.page_content.startswith("\n# Page Not Found"):
            not_found += 1
            continue

        docs.append(doc)
        found += 1

        if len(docs) >= batch_size:
            vectorstore.add_documents(docs)
            docs.clear()

    if docs:
        vectorstore.add_documents(docs)

    print(f"watsonx Orchestrate docs: {found} chunks added ({not_found} not-found skipped)")
    return found


def load_and_index_ibm_developer_docs(urls: list[str], vectorstore: AstraDBVectorStore) -> int:
    """Crawl and index IBM Developer tutorials in batches."""
    not_found = 0
    found = 0
    batch_size = 50

    docs = []
    for doc in load_ibm_developer_html_pages(urls):
        if doc.page_content.startswith("\n# Page Not Found"):
            not_found += 1
            continue

        docs.append(doc)
        found += 1

        if len(docs) >= batch_size:
            vectorstore.add_documents(docs)
            docs.clear()

    if docs:
        vectorstore.add_documents(docs)

    print(f"IBM Developer tutorials: {found} chunks added ({not_found} not-found skipped)")
    return found


async def main() -> None:
    # Build list of URLs to crawl from sitemap (filtered to tools section)
    wxo_urls = [
        url
        for sitemap_url in SITEMAPS
        for url in load_pages_from_sitemap(sitemap_url, url_prefix=SITEMAP_URL_PREFIX)
    ]

    print(f"WXO_URLS length = {len(wxo_urls)}")
    print(f"IBM_DEVELOPER_URLS length = {len(IBM_DEVELOPER_URLS)}")

    # Initialize AstraDBVectorStore using autodetect_collection=True
    # Embeddings are computed server-side by Astra DB Vectorize
    vectorstore = AstraDBVectorStore(
        collection_name=ASTRA_DB_COLLECTION,
        api_endpoint=ASTRA_DB_API_ENDPOINT,
        token=ASTRA_DB_APPLICATION_TOKEN,
        autodetect_collection=True,
    )

    print("Clearing existing documents from collection...")
    vectorstore.clear()

    print("\n--- Crawling & Indexing watsonx Orchestrate Docs ---")
    wxo_chunks = await load_and_index_wxo_docs(wxo_urls, vectorstore)

    print("\n--- Crawling & Indexing IBM Developer Tutorials ---")
    ibm_chunks = load_and_index_ibm_developer_docs(IBM_DEVELOPER_URLS, vectorstore)

    print("\n========================================")
    print(f"Ingestion Complete:")
    print(f"  - watsonx Orchestrate Docs: {wxo_chunks} chunks")
    print(f"  - IBM Developer Tutorials:  {ibm_chunks} chunks")
    print(f"  - Total Ingested to Astra:   {wxo_chunks + ibm_chunks} chunks")
    print("========================================")


if __name__ == "__main__":
    asyncio.run(main())
