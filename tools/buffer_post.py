"""Send a story to Buffer: ``python -m tools.buffer_post <name> --image card.png [--video reel.mp4]``.

Instagram gets the reel, or the card when the story has none; X gets the card. With ``REELS_AUTOPOST=true``
a post is published at once, or at the time its story was given, with nobody's approval (owner, 26 Dec 2026);
otherwise, and for a story whose moment has passed (``still_true``), it is saved as a draft. A post the
channel already has is not sent again, and a story sent is marked in R2 for ``tools/reel_data.py``. Without ``BUFFER_API_KEY`` it says so and stops.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import time as clock
from datetime import datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import requests

from storage.object_backend import r2_from_env
from tools.build_reel import REELS, SENT

API = "https://api.buffer.com"
UPLOADS = "https://uploads.buffer.com/uploads"
ACCOUNT = "cupel_research"
IST = ZoneInfo("Asia/Kolkata")
SERVICES = ("twitter", "instagram")
X_LIMIT = 280
INSTAGRAM_TAGS = 5  # what Instagram's own app takes in one caption
IPO_UNTIL = time(16)  # bidding shuts at 17:00: "closes today" an hour before is no use to anyone
SEEN_FOR = timedelta(days=3)
DELIVERY_SECONDS = 600
POLL_SECONDS = 60

CREATE_POST = """mutation Send($input: CreatePostInput!) {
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
    for kept in (paragraphs, [*paragraphs[:-2], paragraphs[-1]], [paragraphs[0], paragraphs[-1]]):  # the quote goes first
        for count in range(len(tags), min(2, len(tags)) - 1, -1):
            if x_length(text(kept, count)) <= X_LIMIT:
                return text(kept, count)
    raise ValueError(f"the caption is too long for X: {paragraphs[0]!r}")


def waits_until(story: dict[str, Any], now: datetime) -> datetime | None:
    """The time a story was given to go out, while it is still ahead."""
    at = story.get("publish_at") and datetime.fromisoformat(story["publish_at"])
    return at if at and at > now + timedelta(minutes=3) else None


def still_true(story: dict[str, Any], now: datetime) -> bool:
    """Whether the story may go out: on its own day, an IPO's last day only while it is of use, and a filing until
    the time it was given."""
    if waits_until(story, now):
        return True
    return story["day"] == now.date().isoformat() and (story["kind"] != "ipo" or now.time() < IPO_UNTIL)


def is_personal(channel: dict[str, Any]) -> bool:
    """A personal Instagram account: Buffer can only remind the owner to post to one."""
    return channel["service"] == "instagram" and channel.get("type") == "profile"


def post_input(channel: dict[str, Any], story: dict[str, Any], asset: dict[str, Any], *, publish: bool,
               at: datetime | None = None) -> dict[str, Any]:
    """One channel's post: published at once, or at its time, or a draft."""
    instagram, personal = channel["service"] == "instagram", is_personal(channel)
    publish = publish and not personal
    post: dict[str, Any] = {
        "channelId": channel["id"],
        "text": caption_for(channel["service"], story["caption"], story["tags"]),
        "schedulingType": "notification" if personal else "automatic",
        "mode": ("customScheduled" if at else "shareNow") if publish else "addToQueue",
        "saveToDraft": not publish,
        "assets": [asset],
    }
    if publish and at:
        post["dueAt"] = at.astimezone(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    if instagram:
        reel = "video" in asset
        post["metadata"] = {"instagram": {"type": "reel" if reel else "post", "shouldShareToFeed": True}}
        if reel:  # its narrator is a synthetic voice, which Instagram asks to be told
            post["metadata"]["instagram"]["isAiGenerated"] = True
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


    def look(self, organization: str, since: datetime) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """The organization's channels, and its posts and drafts made since then, newest first, with what became of each:
        one request for both, since the free plan allows about 65 a day. The dates are compared here: Buffer's own
        ``startDate`` filter answers with no posts at all (26 Dec 2026)."""
        found = self.query(
            """query Look($channels: ChannelsInput!, $posts: PostsInput!) {
              channels(input: $channels) { id name service type }
              posts(first: 50, input: $posts) { edges { node { id text status createdAt channelId } } }
            }""",
            {"channels": {"organizationId": organization},
             "posts": {"organizationId": organization, "sort": [{"field": "createdAt", "direction": "desc"}]}})
        posts = [edge["node"] for edge in found["posts"]["edges"] or []]
        return found["channels"], [post for post in posts if datetime.fromisoformat(post["createdAt"]) >= since]


class NotSent(RuntimeError):
    """A channel did not get the story; ``done`` says what became of it on the others."""

    def __init__(self, message: str, done: dict[str, str]) -> None:
        super().__init__(message)
        self.done = done


def undelivered(buffer: Buffer, organization: str, sending: dict[str, str], since: datetime, *, pause: float) -> dict[str, str]:
    """Wait until Buffer has published the posts (service: post id); those it could not, or has not in time, with their status."""
    status = dict.fromkeys(sending, "sending")
    for _ in range(int(DELIVERY_SECONDS / pause) if pause else 3):
        clock.sleep(pause)
        now = {post["id"]: post["status"] for post in buffer.look(organization, since)[1]}
        status = {service: now.get(post, status[service]) for service, post in sending.items()}
        if all(state in ("sent", "error") for state in status.values()):
            break
    return {service: state for service, state in status.items() if state != "sent"}


def send(buffer: Buffer, story: dict[str, Any], image: Path, video: Path | None = None, *, publish: bool,
         now: datetime | None = None, pause: float = POLL_SECONDS) -> dict[str, str]:
    """What became of the story on each service: published, waiting for its time, a draft, or already there."""
    now = now or datetime.now(IST)
    since = now - SEEN_FOR
    publish, at = publish and still_true(story, now), waits_until(story, now)
    done: dict[str, str] = {}
    failed = []
    for organization in buffer.query("{ account { organizations { id } } }")["account"]["organizations"]:
        channels, posts = buffer.look(organization["id"], since)
        sending: dict[str, str] = {}
        for channel in our_channels(channels):
            service = channel["service"]
            live = publish and not is_personal(channel)
            print(f"{service}: {channel.get('type')} account" + (", which Buffer cannot post to by itself" if is_personal(channel) else ""))
            caption = caption_for(service, story["caption"], story["tags"]).strip()
            # a draft waiting there is not a post: publishing goes ahead of it
            if any(p["channelId"] == channel["id"] and (p["text"] or "").strip() == caption and p["status"] != "error"
                   and not (live and p["status"] == "draft") for p in posts):
                done[service] = "already there"
                continue
            try:  # one channel's failure must not cost the other its post
                if video and service == "instagram":
                    asset = {"video": {"id": buffer.upload(video, organization["id"]), "metadata": {"thumbnailOffset": 0}}}
                else:
                    asset = {"image": {"id": buffer.upload(image, organization["id"])}}
                result = buffer.query(CREATE_POST, {"input": post_input(channel, story, asset, publish=live, at=at)})["createPost"]
                if "post" not in result:
                    raise RuntimeError(f"Buffer refused it: {result.get('message')}")
                if live and not at:
                    sending[service] = result["post"]["id"]
                done[service] = (f"waiting for {at:%d %b %H:%M}" if at else "published") if live else "draft"
            except (RuntimeError, requests.RequestException) as exc:
                failed.append(f"{service}: {exc}")
        if sending:
            for service, status in undelivered(buffer, organization["id"], sending, since, pause=pause).items():
                if status == "error":  # one still on its way may yet arrive: it is not to be sent twice
                    del done[service]
                failed.append(f"{service}: Buffer has not published the post: its status is {status}")
    if failed:
        raise NotSent("; ".join(failed), done)
    return done


def mark_sent(name: str, done: dict[str, str]) -> None:
    """Tell the next run this story is out, so it picks another. Without the mark it is picked again, and found
    "already there": a wasted render, never a second post."""
    try:
        r2_from_env().put(SENT.format(name), json.dumps(done).encode(), "application/json")
    except (ValueError, RuntimeError, requests.RequestException) as exc:
        print(f"::warning::{name} is out, but not marked as sent: {exc}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("name", help="a file in reels/data, without .json")
    parser.add_argument("--image", type=Path, required=True)
    parser.add_argument("--video", type=Path)
    args = parser.parse_args()
    key = os.environ.get("BUFFER_API_KEY", "").strip()
    if not key:
        print("::notice::No BUFFER_API_KEY secret, so nothing was sent to Buffer.")
        return 0
    story = json.loads((REELS / "data" / f"{args.name}.json").read_text(encoding="utf-8"))
    publish = os.environ.get("REELS_AUTOPOST", "").strip().lower() == "true"
    if publish and not still_true(story, datetime.now(IST)):
        print(f"::warning::{args.name} is no longer true today, so it is a draft, not a post.")
    try:
        done = send(Buffer(key), story, args.image, args.video, publish=publish)
    except NotSent as exc:
        if exc.done:
            mark_sent(args.name, exc.done)
        raise
    if done:
        mark_sent(args.name, done)
    print(f"::notice::{args.name}: " + (", ".join(f"{service} {what}" for service, what in done.items()) or "no channel of ours in Buffer"))
    for service in set(SERVICES) - set(done):
        print(f"::warning::{ACCOUNT} on {service} is not connected in Buffer, so it has no post.")
    return 0 if done else 1


if __name__ == "__main__":
    raise SystemExit(main())
