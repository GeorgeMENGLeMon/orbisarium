"""Local-only query planning for the Reader search/open loop."""
from contextlib import closing
from http.client import HTTPConnection, HTTPException
import json

from pydantic import BaseModel, ConfigDict, Field, ValidationError


MODEL = "llama3.2:latest"


class OllamaUnavailable(Exception):
    pass


class SearchQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    query: str = Field(min_length=1, max_length=512)


def chat(messages):
    body = json.dumps({
        "model": MODEL, "messages": messages, "format": SearchQuery.model_json_schema(), "stream": False,
        "options": {"temperature": 0, "num_ctx": 4096, "num_predict": 160},
    })
    try:
        with closing(HTTPConnection("127.0.0.1", 11434, timeout=35)) as conn:
            conn.request("POST", "/api/chat", body, {"Content-Type": "application/json"})
            with conn.getresponse() as response:
                if response.status != 200:
                    raise OllamaUnavailable
                data = json.loads(response.read(32_769))
        if data["model"] != MODEL or data["done"] is not True or data["done_reason"] != "stop":
            raise OllamaUnavailable
        return SearchQuery.model_validate_json(data["message"]["content"]).query
    except (HTTPException, OSError, ValueError, KeyError, TypeError, ValidationError) as exc:
        raise OllamaUnavailable from exc


def rewrite(user_message):
    instruction = (
        "Turn the request into a short article search query. Keep exact names, titles, and explicit dates. "
        "Remove conversational filler and translate subject keywords to English only when useful. "
        "Never invent a publication, organization or date. Respond only with the requested JSON."
    )
    return chat([{"role": "system", "content": instruction}, user_message])
