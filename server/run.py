import os, uvicorn
if __name__ == "__main__":
    uvicorn.run("octop_spaces.app:app",
                host=os.environ.get("OCTOP_SPACES_HOST", "127.0.0.1"),
                port=int(os.environ.get("OCTOP_SPACES_PORT", "8765")))
