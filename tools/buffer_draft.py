"""Save a rendered reel in Buffer as a draft: ``python -m tools.buffer_draft <name> <video.mp4>``.

One draft per connected channel of ours (X, Instagram). It never publishes: every post is sent with
``saveToDraft``, and the owner approves it in Buffer. Without ``BUFFER_API_KEY`` it says so and stops.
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

CREATE_POST = """mutation Draft($input: CreatePostInput!) {
  createPost(input: $input) {
    ... on PostActionSuccess { post { id } }
    ... on MutationError { message }
  }
}"""


def our_channels(channels: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Only this account's X and Instagram: the key may reach other channels."""
    return [c for c in channels if c["service"] in SERVICES and c["name"].lstrip("@").lower() == ACCOUNT]


def draft_input(channel: dict[str, Any], caption: str, asset_id: str) -> dict[str, Any]:
    """One channel's draft. Buffer can only remind the owner to post to a personal Instagram account."""
    instagram = channel["service"] == "instagram"
    personal = instagram and channel.get("type") == "profile"
    video: dict[str, Any] = {"id": asset_id}
    if instagram:
        video["metadata"] = {"thumbnailOffset": 0}
    post: dict[str, Any] = {
        "channelId": channel["id"],
        "text": caption,
        "schedulingType": "notification" if personal else "automatic",
        "mode": "addToQueue",
        "saveToDraft": True,
        "assets": [{"video": video}],
    }
    if instagram:
        post["metadata"] = {"instagram": {"type": "reel", "shouldShareToFeed": True}}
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

    def upload(self, video: Path, organization: str) -> str:
        def field(value: str) -> str:
            return base64.b64encode(value.encode()).decode()

        response = self.session.post(
            UPLOADS,
            data=video.read_bytes(),
            headers={
                "Tus-Resumable": "1.0.0",
                "Content-Type": "application/offset+octet-stream",
                "Upload-Metadata": f"filename {field(video.name)},organizationId {field(organization)}",
                "Upload-Length": str(video.stat().st_size),
            },
            timeout=300,
        )
        response.raise_for_status()
        return response.json()["id"]


def save_drafts(buffer: Buffer, video: Path, caption: str) -> list[str]:
    """The services a draft was saved for."""
    saved = []
    for organization in buffer.query("{ account { organizations { id } } }")["account"]["organizations"]:
        channels = our_channels(
            buffer.query(
                "query Channels($input: ChannelsInput!) { channels(input: $input) { id name service type } }",
                {"input": {"organizationId": organization["id"]}},
            )["channels"]
        )
        if not channels:
            continue
        asset = buffer.upload(video, organization["id"])
        for channel in channels:
            result = buffer.query(CREATE_POST, {"input": draft_input(channel, caption, asset)})["createPost"]
            if "post" not in result:
                raise RuntimeError(f"Buffer refused the {channel['service']} draft: {result.get('message')}")
            saved.append(channel["service"])
    return saved


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("name", help="a file in reels/data, without .json")
    parser.add_argument("video", type=Path)
    args = parser.parse_args()
    key = os.environ.get("BUFFER_API_KEY", "").strip()
    if not key:
        print("::notice::No BUFFER_API_KEY secret, so no draft was saved in Buffer.")
        return 0
    caption = json.loads((REELS / "data" / f"{args.name}.json").read_text(encoding="utf-8"))["caption"]
    saved = save_drafts(Buffer(key), args.video, caption)
    print(f"::notice::Drafts saved in Buffer for: {', '.join(saved) or 'no channel'}")
    for service in set(SERVICES) - set(saved):
        print(f"::warning::{ACCOUNT} on {service} is not connected in Buffer, so it has no draft.")
    return 0 if saved else 1


if __name__ == "__main__":
    raise SystemExit(main())
