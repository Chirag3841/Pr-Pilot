import asyncio, selectors, sys
import uvicorn

server = uvicorn.Server(uvicorn.Config("backend.main:app"))
if sys.platform == "win32":  # psycopg needs a selector event loop
    factory = lambda: asyncio.SelectorEventLoop(selectors.SelectSelector())
    with asyncio.Runner(loop_factory=factory) as runner:
        runner.run(server.serve())
else:
    asyncio.run(server.serve())

