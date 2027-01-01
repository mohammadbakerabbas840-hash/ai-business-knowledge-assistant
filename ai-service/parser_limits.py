"""Limits shared by the standalone worker, private parser and API gateway."""
from io import BytesIO
import json
import re

MAX_RESPONSE = 8 * 1024**2
MAX_EXPORT = 2 * 1024**2
MAX_HEALTH = 4096
MAX_ERROR = 2048


class ExportBuffer(BytesIO):
    def write(self, data):
        if self.tell() + len(data) > MAX_EXPORT:
            from documents import DocumentError
            raise DocumentError("Spreadsheet export exceeds the size limit.")
        return super().write(data)


_STRUCTURAL = re.compile(r'["\[\]{},]')


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate parser field")
        result[key] = value
    return result


def reject_number(_):
    # Calculated decimals travel as strings. Only counts and row IDs use JSON numbers.
    raise ValueError("Unexpected parser number")


def decode_object(data: bytes, maximum: int, depth_limit: int, token_limit: int) -> dict:
    if len(data) > maximum:
        raise ValueError("Oversized parser response")
    # A byte limit alone permits millions of tiny arrays in the parent process.
    # Skip quoted text (including escaped punctuation) before counting structure.
    text = data.decode("utf-8")
    offset = depth = 0
    for _ in range(token_limit):
        match = _STRUCTURAL.search(text, offset)
        if not match:
            break
        offset = match.end()
        if match[0] == '"':
            _, offset = json.decoder.scanstring(text, offset)
        elif match[0] in "[{":
            depth += 1
            if depth > depth_limit:
                raise ValueError("Excessive parser nesting")
        elif match[0] in "]}":
            depth -= 1
    else:
        raise ValueError("Excessive parser structure")
    obj = json.loads(text, object_pairs_hook=unique_object, parse_constant=reject_number,
                     parse_float=reject_number)
    if not isinstance(obj, dict):
        raise ValueError("Invalid parser response")
    return obj


def message(value) -> str:
    if (not isinstance(value, str) or not 1 <= len(value) <= 250 or not value.strip()
            or any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in value)):
        raise ValueError("Invalid parser message")
    value.encode("utf-8")
    return value


def decode_error(data: bytes) -> str:
    obj = decode_object(data, MAX_ERROR, 1, 8)
    if set(obj) != {"detail"}:
        raise ValueError("Invalid parser error")
    return message(obj["detail"])


def decode_result(data: bytes, analytics: bool, options: dict | None = None) -> dict:
    obj = decode_object(data, MAX_RESPONSE, 16, 50_000)
    if set(obj) == {"error"}:
        from documents import DocumentError
        raise DocumentError(message(obj["error"]))
    if analytics:
        if set(obj) != {"analytics"} or not isinstance(obj["analytics"], dict):
            raise ValueError("Invalid spreadsheet response")
        from parser_sheet import check_sheet
        check_sheet(obj["analytics"], options)
    else:
        chunks = obj.get("chunks")
        if set(obj) != {"chunks"} or not isinstance(chunks, list) or len(chunks) > 500 or any(
            not isinstance(pair, list) or len(pair) != 2 or not isinstance(pair[0], str)
            or len(pair[0]) > 1024 or not isinstance(pair[1], str) or len(pair[1]) > 4000
            for pair in chunks
        ):
            raise ValueError("Invalid parser chunks")
    return obj
