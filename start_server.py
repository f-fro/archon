"""Launch ARCHON web server."""
import sys
sys.path.insert(0, r'D:\papka tamira\archon')
import uvicorn
from archon.server import app
uvicorn.run(app, host='127.0.0.1', port=8000, log_level='info')
