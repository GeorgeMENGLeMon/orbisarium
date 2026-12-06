"""Version-bound navigation intents for the calling Reader, never a global active tab."""
import re
from typing import Literal

from markdown_it import MarkdownIt
from pydantic import BaseModel

from .reading_stream import PageRef, ReadingStreamContextRequest
from .stream_tools import passages


class ReadingExample(BaseModel):
    sectionId: str
    quote: str


class OpenInReader(PageRef):
    action: Literal["open_in_reader"] = "open_in_reader"
    title: str
    publisher: str
    example: ReadingExample | None


EXAMPLE = re.compile(r"\bfor (?:example|instance)\b|例如|比如|举例", re.IGNORECASE)


def source_example(item) -> ReadingExample | None:
    """Return an author's explicitly introduced example, not a generated analogy."""
    parser = MarkdownIt()
    for section in item["sections"]:
        body = section["body"]
        if not EXAMPLE.search(body):
            continue
        for quote in passages({**item, "sections": [section]}, parser):
            if EXAMPLE.search(quote) and quote.endswith((".", "!", "?", "。", "！", "？")) and body.count(quote) == 1:
                return ReadingExample(sectionId=section["id"], quote=quote)
    return None


def resolve_open(stream, ref: PageRef) -> OpenInReader:
    page = stream.context(ReadingStreamContextRequest(active=ref, open=[], includeOpen=False)).active
    return OpenInReader(itemId=page.itemId, versionId=page.versionId, title=page.title, publisher=page.publisher,
                        example=source_example(stream.by_id[page.itemId]))


def install_open_tool(app, stream, prefix):
    @app.post(prefix + "/tools/open", operation_id="open_in_reader")
    def open_in_reader(ref: PageRef) -> OpenInReader:
        """Resolve an exact local version. Only the requesting UI applies this intent."""
        return resolve_open(stream, ref)
