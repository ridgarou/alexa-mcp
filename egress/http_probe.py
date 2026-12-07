"""Readiness probe executed in trusted gateway network namespace by manager."""
import http.client
import json
import sys

def main():
    address = sys.argv[1]
    token = sys.stdin.read()
    payload = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                   "clientInfo": {"name": "guarded-http-readiness", "version": "1"}}})
    headers = {"Host": "alexa-mcp:3001", "Content-Type": "application/json",
               "Accept": "application/json, text/event-stream"}
    for authorized in (False, True):
        conn = http.client.HTTPConnection(address, 3001, timeout=3)
        try:
            if authorized:
                headers["Authorization"] = "Bearer " + token
            conn.request("POST", "/mcp", payload, headers)
            response = conn.getresponse()
            body = response.read(65537)
            if len(body) > 65536 or response.status != (200 if authorized else 401):
                return 1
            if authorized:
                result = json.loads(body)["result"]
                if result["serverInfo"]["name"] != "alexa-mcp":
                    return 1
        except ConnectionRefusedError:
            return 10
        except (OSError, ValueError, KeyError, http.client.HTTPException):
            return 1
        finally:
            conn.close()
    print("HTTP_READY")
    return 0

if __name__ == "__main__":
    sys.exit(main())
