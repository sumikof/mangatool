from pathlib import Path
from .core import Project, json_read, SCHEMA_DIR, MangaError, safe_path
from .render import render
from .layout import make_layout

def serve(root: Path):
    try:
        from mcp.server.fastmcp import FastMCP, Image as MCPImage
    except ImportError as exc:
        raise MangaError("Install the optional MCP dependency: pip install -e '.[mcp]'") from exc
    root=root.resolve()
    mcp=FastMCP("MangaForge", instructions="Generate art panel-by-panel. Edit JSON for page and dialogue. Validate, request pending jobs, generate images outside this tool, attach with the expected hash, and render. Use draft for layout review only. All page coordinates are normalized [0,1].")
    @mcp.tool()
    def create_layout(rows: list[int], margin: float=.055, gutter: float=.025, row_weights: list[float] | None=None, column_weights: list[list[float]] | None=None) -> dict:
        """Mechanically generate normalized panel rectangles: top-to-bottom rows, right-to-left within each row. Weights control panel sizes."""
        return make_layout(rows,margin,gutter,row_weights,column_weights)
    @mcp.tool()
    def get_schema(kind: str) -> dict:
        """Return the exact JSON Schema for either 'project' or 'page'."""
        if kind not in ("project","page"): raise ValueError("kind must be project or page")
        return json_read(SCHEMA_DIR/f"{kind}.schema.json")
    @mcp.tool()
    def get_project() -> dict:
        """Get current project metadata and page source data."""
        p=Project(root)
        return p.snapshot()
    @mcp.tool()
    def get_page(page_id: str) -> dict:
        """Read a page and its revision token before editing."""
        return Project(root).snapshot(page_id)
    @mcp.tool()
    def put_page(page: dict, expected_revision: str | None=None) -> dict:
        """Create a new page or update an existing page with its revision token. Reject invalid layouts."""
        return Project(root).put_page(page,expected_revision)
    @mcp.tool()
    def put_project(project: dict, expected_revision: str) -> dict:
        """Update the shared character and style bible or reorder pages using a revision token."""
        return Project(root).put_project(project,expected_revision)
    @mcp.tool()
    def validate_project(page_id: str | None=None, require_assets: bool=False) -> dict:
        """Check layout boundaries, overlaps, reading order, artwork status, references and text fitting."""
        return Project(root).validate(page_id,require_assets)
    @mcp.tool()
    def list_art_jobs(page_id: str | None=None, all_jobs: bool=False) -> dict:
        """List pending panel artwork requests, generator-neutral prompts, reference files, aspect ratios and job hashes."""
        return Project(root).jobs(page_id,all_jobs)
    @mcp.tool()
    def attach_artwork(page_id: str, panel_id: str, image_path: str, expected_hash: str) -> dict:
        """Import artwork from a project-relative image path (e.g. incoming/a.png), checking the job hash."""
        return Project(root).attach(page_id,panel_id,safe_path(root,image_path),expected_hash)
    @mcp.tool()
    def render_pages(page_id: str | None=None, draft: bool=False, layers: bool=False, pdf: bool=False) -> dict:
        """Compose pages with artwork and mechanical Japanese text, balloons and panel borders. Draft permits missing or stale art."""
        return render(Project(root),page_id,draft,layers,pdf)
    @mcp.tool()
    def preview_page(page_id: str, draft: bool=True):
        """Render and return a page image directly for a vision-capable agent to review."""
        from io import BytesIO
        from PIL import Image
        result=render(Project(root),page_id,draft)
        path=safe_path(root,result["pages"][0]["path"])
        with Image.open(path) as im:
            im.thumbnail((1100,1550),Image.Resampling.LANCZOS)
            buf=BytesIO()
            im.save(buf,format="PNG")
        return MCPImage(data=buf.getvalue(),format="png")
    mcp.run(transport="stdio")
