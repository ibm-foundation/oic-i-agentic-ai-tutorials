from typing import List
from graph_retriever.strategies import Eager
from ibm_watsonx_orchestrate.agent_builder.connections import ConnectionType, ExpectedCredentials
from ibm_watsonx_orchestrate.agent_builder.tools import ToolPermission, tool
from ibm_watsonx_orchestrate.run import connections
from langchain_astradb import AstraDBVectorStore
from langchain_graph_retriever import GraphRetriever
from pydantic import BaseModel, Field

class RAGSearchResults(BaseModel):
    """
    This class represents the search results.
    """
    context_data: str | None = Field(description="Context data for the question")
    document_titles: List[str] | None = Field(description="A list of document titles")


@tool(name="orchestrate_graph_rag_tool",
      permission=ToolPermission.READ_ONLY,
      expected_credentials=[
          ExpectedCredentials(
            app_id = "astradb",
            type = ConnectionType.KEY_VALUE)
        ]
)
def doc_search_graph_rag(question:str) -> RAGSearchResults:
    """
    Retrieve context data to help answer a question using Graph RAG

    :returns: Context data
    """

    astradb_conn = connections.key_value("astradb")

    ASTRA_DB_API_ENDPOINT = astradb_conn['ASTRA_DB_API_ENDPOINT']
    ASTRA_DB_APPLICATION_TOKEN = astradb_conn['ASTRA_DB_APPLICATION_TOKEN']

    COLLECTION = "wxo_docs"
    vectorstore = AstraDBVectorStore(
        collection_name=COLLECTION,
        api_endpoint=ASTRA_DB_API_ENDPOINT,
        token=ASTRA_DB_APPLICATION_TOKEN,
        autodetect_collection=True,
    )

    # Request up to 11 results, 10 from semantic search and 1 from graph traversal
    graph_retriever = GraphRetriever(
        store = vectorstore,
        edges = [("hyperlinks", "url")],
        strategy = Eager(k=6, start_k=5, max_depth=1)
    )
    
    # invoke the query
    query_results = graph_retriever.invoke(question)
    
    # Concatenate the results
    results_str = ""
    chunks_used = []
    for result in query_results:
        results_str += result.page_content
        results_str += "\n\n------------"
        chunks_used.append(result.metadata['id'])

    result = RAGSearchResults(
        context_data=results_str,
        document_titles=chunks_used
    )

    return result