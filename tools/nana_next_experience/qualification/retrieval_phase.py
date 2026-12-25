"""Run one phase of the synthetic binary switch inside the isolated mount."""

import json
from pathlib import Path
import sys

sys.path[:0] = ["/bundle/src", "/fixtures", "/deps"]

from nana_core.life.application import LifeApplication
from nana_core.life.config import LifeConfig, write_config
from nana_core.life.memory_notes import save
from nana_core.life.portable_runtime import configuration
from nana_core.presence.authority import VirtualClock
from nana_core.presence.contracts import SECOND
from nana_core.storage import digest
from tests.independent_life.test_dialogue import relay
from tests.independent_life.test_note_recall import render_from_supplied_sources


def main():
    home = Path("/run/life")
    request = json.load(sys.stdin)
    if request["init"]:
        c = configuration("/bundle")
        write_config(home, LifeConfig(
            project_root=c.project_root, materials=c.materials, practice=c.practice, heldout=c.heldout,
            transfer=c.transfer, max_autonomous_materials=0, activity_interval_seconds=.5,
        ))
    clock = VirtualClock(request["when"])
    hints = {}

    def interpret(call):
        text = call["role_input"]["dialogue"]["text"]
        return {"recall_saved_note": True, "recall_query_terms": hints.get(text, [text])}

    with (
        relay(home, "CHAT", renderer=render_from_supplied_sources, meaning_builder=interpret) as (router, calls),
        LifeApplication(home, clock=clock, router=router) as app,
    ):
        app.pause()
        correction = None
        for op, key, data in request["inputs"]:
            clock.advance(SECOND)
            if op == "note":
                text, cue = data
                extra = {}
                if cue == "correct":
                    if not correction:
                        raise ValueError("MISSING_RECALL_EXCHANGE")
                    extra["recall_exchange_id"] = correction
                elif cue:
                    extra["recall_cue"] = cue
                save(app, text=text, request_id=key, request_digest=digest(data), privacy="PROJECT", **extra)
            elif op == "study":
                app.pause(False)
                app.runtime.work.note_retrieval_growth.slice("project-work")
                for _ in range(32):
                    clock.advance(SECOND)
                    app.runtime.step()
                app.pause()
            elif op == "ask":
                text, terms = data
                hints[text] = terms or [text]
                count = len(calls)
                reply = app.chat(text, privacy="PROJECT", retain_shared_life=True)
                if [c["cognitive_role"] for c in calls[count:]] != ["INTERPRET", "SOCIAL"]:
                    raise ValueError("INCOMPLETE_FIXTURE_CALLS", count, reply.get("provider_state"),
                                     reply.get("render_state"))
                correction = reply.get("recall_exchange_id")
            else:
                raise ValueError("INVALID_PROBE")
    print(clock.utc_now_us())


if __name__ == "__main__":
    main()
