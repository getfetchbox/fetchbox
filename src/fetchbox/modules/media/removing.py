"""Removing titles: one (DELETE /titles/{id}) or several at once (the Library's Select), the
latter as a job, so a long list (files to recycle, media servers to tell) never holds up
the page. Files are kept unless asked; a file another title shares always stays."""

from __future__ import annotations

from typing import Any

import structlog

from fetchbox.core.errors import NotFoundError, ProblemError
from fetchbox.core.events import Actor
from fetchbox.core.jobs import JobContext, JobRunner

log = structlog.get_logger(__name__)

JOB = "titles.remove"


class Removes:
    def __init__(self, jobs: JobRunner, media: Any, library: Any) -> None:
        self.jobs = jobs
        self.media = media
        self.library = library

    def register(self) -> None:
        @self.jobs.handler(JOB, queue="io", max_attempts=1)
        async def _run(ctx: JobContext) -> dict[str, Any]:
            return await self.run(ctx)

    async def remove(
        self, title_id: str, *, delete_files: bool, actor: Actor, if_match: str | None = None
    ) -> None:
        """The title and its wanted items gone; ``delete_files``: its own files too (to the
        recycle folder). A file that can't be deleted: ProblemError, and the title stays."""
        if delete_files:
            await self.media.check_title(title_id, if_match)
            for f, items in await self.library.files(title_id):
                if await self.media.only_its_items(title_id, items):
                    await self.library.delete_file(f.id, delete_from_disk=True, actor=actor,
                                                   named_subtitles=True)  # fmt: skip
        await self.media.delete_title(title_id, if_match=if_match, actor=actor)

    async def queue(self, ids: list[str], *, delete_files: bool, actor: Actor) -> str:
        job = await self.jobs.enqueue(
            JOB, {"ids": ids, "delete_files": delete_files, "actor": actor.model_dump()}
        )
        assert job is not None  # (no dedupe key: always queued)
        return job.id

    async def run(self, ctx: JobContext) -> dict[str, Any]:
        ids: list[str] = list(ctx.payload.get("ids") or [])
        delete_files = bool(ctx.payload.get("delete_files"))
        actor = Actor.model_validate(ctx.payload["actor"])
        removed = 0
        failed: list[dict[str, str]] = []
        for i, title_id in enumerate(ids):
            await ctx.check_cancelled()
            name = title_id
            try:
                name = (await self.media.get_title(title_id)).name
                await self.remove(title_id, delete_files=delete_files, actor=actor)
                removed += 1
            except NotFoundError:
                pass  # (gone already)
            except ProblemError as exc:
                failed.append({"id": title_id, "name": name, "error": exc.problem.detail or ""})
                log.warning("titles.remove_failed", title=title_id, error=exc.problem.detail)
            await ctx.progress((i + 1) / len(ids), name)
        return {"removed": removed, "failed": failed}
