"""
Coda MCP Server

An MCP server that provides access to Coda documents, tables, and rows.
Allows reading and writing data to Coda through the Coda API.

Install dependencies:
    pip install requests pydantic

Set environment variable:
    export CODA_API_TOKEN=your_coda_api_token

Usage:
    python coda_mcp_server.py

Or with uv:
    uv run mcp dev coda_mcp_server.py
"""

import json
import os
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Union

import requests
from pydantic import BaseModel, Field
from dotenv import load_dotenv

from mcp.server.fastmcp import Context, FastMCP
from mcp.server.session import ServerSession

# Load environment variables from .env file
load_dotenv()


class CodaConfig(BaseModel):
    """Configuration for Coda API"""
    api_token: str
    base_url: str = "https://coda.io/apis/v1"


class CodaDoc(BaseModel):
    """Coda document structure"""
    id: str
    type: str
    href: str
    # Make these fields optional
    browserLink: Optional[str] = None
    icon: Optional[Dict[str, Any]] = None
    name: str
    owner: str
    ownerName: Optional[str] = None
    createdAt: Optional[datetime] = None
    updatedAt: Optional[datetime] = None

class CodaPage(BaseModel):
    """Coda page structure"""
    id: str
    type: str
    href: str
    name: str
    subtitle: str
    contentType: str
    isHidden: bool
    isEffectivelyHidden: bool
    browserLink: str
    children: List[Any]
    icon: Optional[Dict[str, Any]] = None
    authors: Optional[List[Dict[str, Any]]] = None
    createdAt: Optional[datetime] = None
    updatedAt: Optional[datetime] = None
    createdBy: Optional[Dict[str, Any]] = None
    updatedBy: Optional[Dict[str, Any]] = None

class CodaTable(BaseModel):
    """Coda table structure"""
    id: str
    type: str
    href: str
    name: str
    tableType: Optional[str] = None
    browserLink: Optional[str] = None
    displayColumn: Optional[Dict[str, Any]] = None
    rowCount: Optional[int] = None
    viewId: Optional[str] = None
    sorts: Optional[List[Dict[str, Any]]] = None
    layout: Optional[str] = None

class CodaColumn(BaseModel):
    """Coda column structure"""
    id: str
    type: str
    href: str
    name: str
    display: Optional[bool] = None
    calculated: Optional[bool] = None
    formula: Optional[str] = None
    default_value: Optional[str] = None
    format: Dict[str, Any]


class CodaRow(BaseModel):
    """Coda row structure"""
    id: str
    type: str
    href: str
    name: str
    index: int
    browserLink: str
    createdAt: datetime
    updatedAt: datetime
    values: Dict[str, Any]


class CodaClient:
    """Client for interacting with Coda API"""

    def __init__(self, config: CodaConfig):
        self.config = config
        self.session = requests.Session()
        self.session.headers.update({
            'Authorization': f'Bearer {config.api_token}',
            'Content-Type': 'application/json'
        })

    def _request(self, method: str, endpoint: str, **kwargs) -> requests.Response:
        """Make a request to the Coda API"""
        url = f"{self.config.base_url}{endpoint}"
        response = self.session.request(method, url, timeout=30, **kwargs)
        try:
            response.raise_for_status()
            return response
        except requests.exceptions.HTTPError as e:
            # Print the URL and the exact error message from the API
            print(f"DEBUG: HTTP Error for URL: {url}")
            print(f"DEBUG: Response Body: {e.response.text}")
            raise # Re-raise the exception to allow it to be caught by the tool's handler

    def get_page_content_async(self, doc_id: str, page_id_or_name: str) -> str:
        """
        Gets the content of a page as markdown using an asynchronous export job.
        This mirrors the behavior of the TypeScript code you provided.
        """
        export_endpoint = f'/docs/{doc_id}/pages/{page_id_or_name}/export'

        # Step 1: Begin the export job
        try:
            begin_resp = self._request('POST', export_endpoint, json={'outputFormat': 'markdown'})
            print(f"DEBUG: Initial export response: {begin_resp.text}")
            request_id = begin_resp.json()['id']
        except requests.exceptions.HTTPError as e:
            raise Exception(f"Failed to begin page content export: {e}")

        time.sleep(2)

        # Step 2: Poll for export status
        retries = 0
        max_retries = 12  # Poll for up to 60 seconds (5s * 12 retries)
        download_link = None

        status_endpoint_base = f'{export_endpoint}/{request_id}/status'

        while retries < max_retries:
            time.sleep(5)  # Wait for 5 seconds

            try:
                status_resp = self._request('GET', status_endpoint_base)
                status = status_resp.json().get('status')

                if status == 'complete':
                    download_link = status_resp.json().get('downloadLink')
                    break

            except requests.exceptions.HTTPError as e:
                raise Exception(f"Failed to get page content export status: {e}")

            retries += 1

        if not download_link:
            raise Exception(f"Page content export did not complete after {max_retries} retries.")

        # Step 3: Download the content from the final link
        try:
            download_response = self.session.get(download_link)
            download_response.raise_for_status()
            return download_response.text
        except requests.exceptions.HTTPError as e:
            raise Exception(f"Failed to download exported page content from {download_link}: {e}")


    def get_docs(self, is_owner: bool = None, query: str = None) -> List[CodaDoc]:
        """Get all accessible documents"""
        params = {}
        if is_owner is not None:
            params['isOwner'] = is_owner
        if query:
            params['query'] = query

        response = self._request('GET', '/docs', params=params)
        return [CodaDoc(**doc) for doc in response.json()['items']]

    def get_doc(self, doc_id: str) -> CodaDoc:
        """Get a specific document"""
        response = self._request('GET', f'/docs/{doc_id}')
        return CodaDoc(**response.json())

    def get_pages(self, doc_id: str, limit: int = None, page_token: str = None) -> Dict[str, Any]:
        """Get all pages in a document with pagination support"""
        params = {}
        if limit:
            params['limit'] = limit
        if page_token:
            params['pageToken'] = page_token

        response = self._request('GET', f'/docs/{doc_id}/pages', params=params)
        return response.json()

    def get_tables(self, doc_id: str) -> List[CodaTable]:
        """Get all tables in a document"""
        response = self._request('GET', f'/docs/{doc_id}/tables')
        return [CodaTable(**table) for table in response.json()['items']]

    def get_table(self, doc_id: str, table_id: str) -> CodaTable:
        """Get a specific table"""
        response = self._request('GET', f'/docs/{doc_id}/tables/{table_id}')
        return CodaTable(**response.json())

    def get_columns(self, doc_id: str, table_id: str) -> List[CodaColumn]:
        """Get all columns in a table"""
        response = self._request('GET', f'/docs/{doc_id}/tables/{table_id}/columns')
        return [CodaColumn(**col) for col in response.json()['items']]

    def get_rows(self, doc_id: str, table_id: str, limit: int = 100) -> List[CodaRow]:
        """Get rows from a table"""
        params = {'limit': limit}
        response = self._request('GET', f'/docs/{doc_id}/tables/{table_id}/rows', params=params)
        return [CodaRow(**row) for row in response.json()['items']]

    def get_row(self, doc_id: str, table_id: str, row_id: str) -> CodaRow:
        """Get a specific row"""
        response = self._request('GET', f'/docs/{doc_id}/tables/{table_id}/rows/{row_id}')
        return CodaRow(**response.json())

    def create_row(self, doc_id: str, table_id: str, cells: Dict[str, Any]) -> Dict[str, Any]:
        """Create a new row in a table"""
        data = {
            'rows': [{'cells': cells}]
        }
        response = self._request('POST', f'/docs/{doc_id}/tables/{table_id}/rows', json=data)
        return response.json()

    def update_row(self, doc_id: str, table_id: str, row_id: str, cells: Dict[str, Any]) -> Dict[str, Any]:
        """Update an existing row"""
        data = {
            'row': {'cells': cells}
        }
        response = self._request('PUT', f'/docs/{doc_id}/tables/{table_id}/rows/{row_id}', json=data)
        return response.json()

    def delete_row(self, doc_id: str, table_id: str, row_id: str) -> Dict[str, Any]:
        """Delete a row"""
        response = self._request('DELETE', f'/docs/{doc_id}/tables/{table_id}/rows/{row_id}')
        return response.json()



# Initialize FastMCP server
mcp = FastMCP("Coda Server")


def get_coda_client() -> CodaClient:
    """Get configured Coda client"""
    api_token = os.getenv("CODA_API_TOKEN")
    if not api_token:
        raise ValueError("CODA_API_TOKEN environment variable is required")

    config = CodaConfig(api_token=api_token)
    return CodaClient(config)

def get_column_mapping(client: CodaClient, doc_id: str, table_id: str) -> Dict[str, str]:
    """
    Fetches columns from a Coda table and creates a mapping of
    column IDs to their names.
    """
    columns = client.get_columns(doc_id, table_id)
    mapping = {col.id: col.name for col in columns}
    return mapping
# Resources - for reading data

@mcp.resource("coda://docs")
def list_docs() -> str:
    """List all accessible Coda documents"""
    client = get_coda_client()
    docs = client.get_docs()

    doc_list = []
    for doc in docs:
        doc_list.append({
            "id": doc.id,
            "name": doc.name,
            "owner": doc.ownerName,
            "updatedAt": doc.updatedAt.isoformat() if doc.updatedAt else None,
            "browserLink": doc.browserLink
        })

    return json.dumps(doc_list, indent=2)


@mcp.resource("coda://docs/{doc_id}")
def get_doc_info(doc_id: str) -> str:
    """Get detailed information about a specific document"""
    client = get_coda_client()
    doc = client.get_doc(doc_id)

    return json.dumps({
        "id": doc.id,
        "name": doc.name,
        "owner": doc.ownerName,
        "createdAt": doc.createdAt.isoformat() if doc.createdAt else None,
        "updatedAt": doc.updatedAt.isoformat() if doc.updatedAt else None,
        "browserLink": doc.browserLink,
        "href": doc.href
    }, indent=2)

@mcp.resource("coda://docs/{doc_id}/tables")
def list_tables(doc_id: str) -> str:
    """List all tables in a document"""
    client = get_coda_client()
    tables = client.get_tables(doc_id)

    table_list = []
    for table in tables:
        table_list.append({
            "id": table.id,
            "name": table.name,
            "tableType": table.tableType,
            "rowCount": table.rowCount,
            "browserLink": table.browserLink
        })

    return json.dumps(table_list, indent=2)


@mcp.resource("coda://docs/{doc_id}/tables/{table_id}")
def get_table_info(doc_id: str, table_id: str) -> str:
    """Get detailed information about a specific table"""
    client = get_coda_client()
    table = client.get_table(doc_id, table_id)

    return json.dumps({
        "id": table.id,
        "name": table.name,
        "tableType": table.tableType,
        "rowCount": table.rowCount,
        "displayColumn": table.displayColumn,
        "browserLink": table.browserLink
    }, indent=2)


@mcp.resource("coda://docs/{doc_id}/tables/{table_id}/columns")
def list_columns(doc_id: str, table_id: str) -> str:
    """List all columns in a table"""
    client = get_coda_client()
    columns = client.get_columns(doc_id, table_id)

    column_list = []
    for column in columns:
        column_list.append({
            "id": column.id,
            "name": column.name,
            "display": column.display,
            "calculated": column.calculated,
            "formula": column.formula,
            "format": column.format
        })

    return json.dumps(column_list, indent=2)


@mcp.resource("coda://docs/{doc_id}/tables/{table_id}/rows")
def list_rows(doc_id: str, table_id: str) -> str:
    """List rows in a table"""
    client = get_coda_client()
     # 1. Get the dynamic column mapping
    column_mapping = get_column_mapping(client, doc_id, table_id)

    # 2. Get the rows
    rows = client.get_rows(doc_id, table_id)
    row_list = []
    for row in rows:
        mapped_values = {}
        for key, value in row.values.items():
            # Use the dynamic mapping to get the column name
            new_key = column_mapping.get(key, key)
            mapped_values[new_key] = value

        row_list.append({
            "id": row.id,
            "name": row.name,
            "index": row.index,
            "createdAt": row.createdAt.isoformat(),
            "updatedAt": row.updatedAt.isoformat(),
            "values": mapped_values
        })

    return json.dumps(row_list, indent=2)


# Tools - for modifying data

@mcp.tool()
def search_docs(query: str = "", is_owner: bool = None) -> List[Dict[str, Any]]:
    """Search for Coda documents"""
    client = get_coda_client()
    docs = client.get_docs(is_owner=is_owner, query=query if query else None)

    return [
        {
            "id": doc.id,
            "name": doc.name,
            "owner": doc.ownerName,
            "updatedAt": doc.updatedAt.isoformat() if doc.updatedAt else None,
            "browserLink": doc.browserLink
        }
        for doc in docs
    ]


@mcp.tool()
def get_table_data(doc_id: str, table_id: str, limit: int = 100) -> Dict[str, Any]:
    """Get comprehensive data about a table including columns and rows"""
    client = get_coda_client()

    table = client.get_table(doc_id, table_id)
    columns = client.get_columns(doc_id, table_id)
    # Create the dynamic column mapping
    column_mapping = {col.id: col.name for col in columns}

    rows = client.get_rows(doc_id, table_id, limit=limit)


    return {
        "table": {
            "id": table.id,
            "name": table.name,
            "rowCount": table.rowCount
        },
        "columns": [
            {
                "id": col.id,
                "name": col.name,
                "display": col.display,
                "calculated": col.calculated
            }
            for col in columns
        ],
        "rows": [
            {
                "id": row.id,
                "values": {column_mapping.get(key, key): value for key, value in row.values.items()},
                "updatedAt": row.updatedAt.isoformat()
            }
            for row in rows
        ]
    }


@mcp.tool()
def list_pages(
    doc_id: str,
    limit: Optional[int] = 25,
    page_token: Optional[str] = None
) -> Dict[str, Any]:
    """
    List pages in the current document with pagination.
    Returns the pages and a nextPageToken if more results are available.
    """
    client = get_coda_client()

    # Call the updated client method which returns the full response object
    response_data = client.get_pages(doc_id, limit=limit, page_token=page_token)

    # Use the CodaPage model to validate and process each page item
    pages = [CodaPage(**page).dict() for page in response_data.get('items', [])]

    # Get the next page token from the top-level response
    next_page_token = response_data.get('nextPageToken')

    return {
        "pages": pages,
        "nextPageToken": next_page_token
    }

@mcp.tool()
def get_page_content(
    doc_id: str,
    page_id_or_name: str,
) -> Dict[str, str]:
    """Get the content of a page as markdown using an async export job."""
    client = get_coda_client()
    try:
        content = client.get_page_content_async(doc_id, page_id_or_name)
        return {"content": content}
    except Exception as e:
        return {"error": f"Failed to get page content: {e}"}

@mcp.tool()
def peek_page(
    doc_id: str,
    page_id_or_name: str,
    num_lines: int
) -> Dict[str, str]:
    """Peek into the beginning of a page and return a limited number of lines."""
    client = get_coda_client()
    try:
        content = client.get_page_content_async(doc_id, page_id_or_name)
        if not content:
            return {"content": "Page is empty or has no content."}

        preview_lines = content.splitlines()[:num_lines]
        preview = "\n".join(preview_lines)

        return {"content": preview}
    except Exception as e:
        return {"error": f"Failed to peek page: {e}"}

@mcp.tool()
async def create_table_row(
    doc_id: str,
    table_id: str,
    cells: Dict[str, Any],
    ctx: Context[ServerSession, None]
) -> Dict[str, Any]:
    """Create a new row in a Coda table"""
    await ctx.info(f"Creating row in table {table_id}")

    client = get_coda_client()
    result = client.create_row(doc_id, table_id, cells)

    await ctx.info("Row created successfully")
    return result


@mcp.tool()
async def update_table_row(
    doc_id: str,
    table_id: str,
    row_id: str,
    cells: Dict[str, Any],
    ctx: Context[ServerSession, None]
) -> Dict[str, Any]:
    """Update an existing row in a Coda table"""
    await ctx.info(f"Updating row {row_id} in table {table_id}")

    client = get_coda_client()
    result = client.update_row(doc_id, table_id, row_id, cells)

    await ctx.info("Row updated successfully")
    return result


@mcp.tool()
async def delete_table_row(
    doc_id: str,
    table_id: str,
    row_id: str,
    ctx: Context[ServerSession, None]
) -> Dict[str, Any]:
    """Delete a row from a Coda table"""
    await ctx.warning(f"Deleting row {row_id} from table {table_id}")

    client = get_coda_client()
    result = client.delete_row(doc_id, table_id, row_id)

    await ctx.info("Row deleted successfully")
    return result


@mcp.tool()
def find_rows_by_column_value(
    doc_id: str,
    table_id: str,
    column_name: str,
    value: Any,
    limit: int = 100
) -> List[Dict[str, Any]]:
    """Find rows in a table where a specific column matches a value"""
    client = get_coda_client()

    # Create the dynamic column mapping
    column_mapping = {col.id: col.name for col in client.get_columns(doc_id, table_id)}

    # Reverse the mapping to get the column ID from the name
    reverse_mapping = {v: k for k, v in column_mapping.items()}
    column_id = reverse_mapping.get(column_name)

    # If the column name isn't found, return an error or an empty list
    if not column_id:
        return []

    rows = client.get_rows(doc_id, table_id, limit=limit)

    matching_rows = []
    for row in rows:
        # Check for the column ID in the row values
        if column_id in row.values and row.values[column_id] == value:
            # Map the values for the output
            mapped_values = {column_mapping.get(key, key): value for key, value in row.values.items()}
            matching_rows.append({
                "id": row.id,
                "name": row.name,
                "values": mapped_values,
                "updated_at": row.updated_at.isoformat() if row.updated_at else None
            })

    return matching_rows


@mcp.tool()
def get_column_values(
    doc_id: str,
    table_id: str,
    column_name: str,
    limit: int = 100
) -> List[Any]:
    """
    Get all values from a specific column using the column's human-readable name.
    """
    client = get_coda_client()

    # Create the dynamic column mapping to get ID from name
    column_mapping = {col.name: col.id for col in client.get_columns(doc_id, table_id)}

    # Use the mapping to get the column ID from the provided name
    column_id = column_mapping.get(column_name)

    # Handle the case where the column name is not found
    if not column_id:
        # You can raise an error or return an empty list for a clean result
        return []

    rows = client.get_rows(doc_id, table_id, limit=limit)

    values = []
    for row in rows:
        # Now use the correct column ID to access the value
        if column_id in row.values:
            values.append(row.values[column_id])

    return values


# Prompts for common operations

@mcp.prompt()
def analyze_table_data(doc_id: str, table_id: str) -> str:
    """Generate a prompt for analyzing data in a Coda table"""
    return f"""
Please analyze the data in the Coda table. Here's what I'd like you to do:

1. First, get the table structure using get_table_data with doc_id="{doc_id}" and table_id="{table_id}"
2. Examine the columns and their types
3. Look at the data patterns in the rows
4. Provide insights about:
   - Data quality and completeness
   - Trends or patterns you notice
   - Suggestions for data cleanup or improvement
   - Key metrics or summaries

Focus on actionable insights that would be valuable for data management and decision making.
"""


@mcp.prompt()
def create_row_template(doc_id: str, table_id: str) -> str:
    """Generate a prompt for creating a new row with proper structure"""
    return f"""
I want to create a new row in a Coda table. Please help me:

1. First, get the table structure using the resource "coda://docs/{doc_id}/tables/{table_id}/columns"
2. Show me the available columns and their formats
3. Ask me for the values I want to set for each column
4. Use the create_table_row tool to add the new row with proper formatting

Make sure to validate that the data types match what the columns expect.
"""


if __name__ == "__main__":
    # Run the server
    mcp.run()