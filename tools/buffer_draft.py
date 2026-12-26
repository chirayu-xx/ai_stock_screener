"""Save a story in Buffer as drafts: ``python -m tools.buffer_draft <name> --image card.png [--video reel.mp4]``.

Instagram gets the reel, or the card when the story has none; X gets the card (owner, 26 Dec 2026). It
never publishes: every post is sent with ``saveToDraft``, and the owner approves it in Buffer. Without
``BUFFER_API_KEY`` it says so and stops.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
from pathlib import Path
from typing import Any

import requests

from tools.build_reel import REELS

API = "https://api.buffer.com"
UPLOADS = "https://uploads.buffer.com/uploads"
ACCOUNT = "cupel_research"
SERVICES = ("twitter", "instagram")
X_LIMIT = 280
INSTAGRAM_TAGS = 5  # what Instagram's own app takes in one caption

CREATE_POST = """mutation Draft($input: CreatePostInput!) {
  createPost(input: $input) {
    ... on PostActionSuccess { post { id } }
    ... on MutationError { message }
  }
}"""


def our_channels(channels: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Only this account's X and Instagram: the key may reach other channels."""
    return [c for c in channels if c["service"] in SERVICES and c["name"].lstrip("@").lower() == ACCOUNT]


def x_length(text: str) -> int:
    """X's count: a character outside Latin and common punctuation (₹, −) counts as two."""
    return sum(1 if ord(c) <= 4351 or 8192 <= ord(c) <= 8205 or 8208 <= ord(c) <= 8223 else 2 for c in text)


def caption_for(service: str, caption: str, tags: list[str]) -> str:
    """The caption and its hashtags. On X, what does not fit goes in this order: hashtags past the
    first two, then the detail between the first line and the source, which the card shows anyway."""
    def text(paragraphs: list[str], count: int) -> str:
        return "\n\n".join([*paragraphs, " ".join(f"#{tag}" for tag in tags[:count])]).strip()

    paragraphs = caption.split("\n\n")
    if service == "instagram":
        return text(paragraphs, INSTAGRAM_TAGS)
    for kept in (paragraphs, [paragraphs[0], paragraphs[-1]]):
        for count in range(len(tags), min(2, len(tags)) - 1, -1):
            if x_length(text(kept, count)) <= X_LIMIT:
                return text(kept, count)
    raise ValueError(f"the caption is too long for X: {paragraphs[0]!r}")


def draft_input(channel: dict[str, Any], story: dict[str, Any], asset: dict[str, Any]) -> dict[str, Any]:
    """One channel's draft. Buffer can only remind the owner to post to a personal Instagram account."""
    instagram = channel["service"] == "instagram"
    personal = instagram and channel.get("type") == "profile"
    post: dict[str, Any] = {
        "channelId": channel["id"],
        "text": caption_for(channel["service"], story["caption"], story["tags"]),
        "schedulingType": "notification" if personal else "automatic",
        "mode": "addToQueue",
        "saveToDraft": True,
        "assets": [asset],
    }
    if instagram:
        post["metadata"] = {"instagram": {"type": "reel" if "video" in asset else "post", "shouldShareToFeed": True}}
    return post


class Buffer:
    def __init__(self, key: str) -> None:
        self.session = requests.Session()
        self.session.headers["Authorization"] = f"Bearer {key}"

    def query(self, query: str, variables: dict[str, Any] | None = None) -> dict[str, Any]:
        response = self.session.post(API, json={"query": query, "variables": variables or {}}, timeout=60)
        response.raise_for_status()
        body = response.json()
        if body.get("errors"):
            raise RuntimeError("; ".join(error["message"] for error in body["errors"]))
        return body["data"]

    def upload(self, file: Path, organization: str) -> str:
        def field(value: str) -> str:
            return base64.b64encode(value.encode()).decode()

        response = self.session.post(
            UPLOADS,
            data=file.read_bytes(),
            headers={
                "Tus-Resumable": "1.0.0",
                "Content-Type": "application/offset+octet-stream",
                "Upload-Metadata": f"filename {field(file.name)},organizationId {field(organization)}",
                "Upload-Length": str(file.stat().st_size),
            },
            timeout=300,
        )
        response.raise_for_status()
        return response.json()["id"]


def save_drafts(buffer: Buffer, story: dict[str, Any], image: Path, video: Path | None = None) -> list[str]:
    """The services a draft was saved for."""
    saved = []
    for organization in buffer.query("{ account { organizations { id } } }")["account"]["organizations"]:
        channels = our_channels(
            buffer.query(
                "query Channels($input: ChannelsInput!) { channels(input: $input) { id name service type } }",
                {"input": {"organizationId": organization["id"]}},
            )["channels"]
        )
        for channel in channels:
            if video and channel["service"] == "instagram":
                asset = {"video": {"id": buffer.upload(video, organization["id"]), "metadata": {"thumbnailOffset": 0}}}
            else:
                asset = {"image": {"id": buffer.upload(image, organization["id"])}}
            result = buffer.query(CREATE_POST, {"input": draft_input(channel, story, asset)})["createPost"]
            if "post" not in result:
                raise RuntimeError(f"Buffer refused the {channel['service']} draft: {result.get('message')}")
            saved.append(channel["service"])
    return saved


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("name", help="a file in reels/data, without .json")
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--video", type=Path)
    args = parser.parse_args()
    key = os.environ.get("BUFFER_API_KEY", "").strip()
    if not key:
        print("::notice::No BUFFER_API_KEY secret, so no draft was saved in Buffer.")
        return 0
    story = json.loads((REELS / "data" / f"{args.name}.json").read_text(encoding="utf-8"))
    saved = save_drafts(Buffer(key), story, args.image, args.video)
    print(f"::notice::Drafts saved in Buffer for: {', '.join(saved) or 'no channel'}")
    for service in set(SERVICES) - set(saved):
        print(f"::warning::{ACCOUNT} on {service} is not connected in Buffer, so it has no draft.")
    return 0 if saved else 1


if __name__ == "__main__":
    raise SystemExit(main())
