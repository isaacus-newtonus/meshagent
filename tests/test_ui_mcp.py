import asyncio
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(importlib.util.find_spec("streamlit"), "streamlit not installed")
class StreamlitAppTests(unittest.TestCase):
    def test_app_renders_and_generates(self):
        from streamlit.testing.v1 import AppTest

        app = AppTest.from_file(str(ROOT / "scripts" / "streamlit_app.py"), default_timeout=180)
        app.run()
        self.assertFalse(app.exception)
        self.assertTrue(any("MeshAgent" in title.value for title in app.title))
        app.selectbox[0].set_value("rectangle").run()
        app.button[0].click().run()
        self.assertFalse(app.exception)
        self.assertTrue(any("passed" in sub.value for sub in app.subheader))


@unittest.skipUnless(importlib.util.find_spec("mcp"), "mcp not installed")
class McpServerTests(unittest.TestCase):
    def test_server_lists_and_calls_tools(self):
        from mesh_agent.mcp_server import build_server

        server = build_server()
        tools = asyncio.run(server.list_tools())
        names = {tool.name for tool in tools}
        self.assertEqual(names, {"generate_validated_mesh", "list_capabilities"})
        result = asyncio.run(server.call_tool("list_capabilities", {}))
        text = "".join(content.text for content in result.content if hasattr(content, "text"))
        self.assertIn("generate_mesh", text)


if __name__ == "__main__":
    unittest.main()
