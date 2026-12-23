"""Tests for the combined_claim flag and the prompt that goes with it (PRD R14, ADR-0036).

A summary can join two true facts from different dossier lines into a false claim. Every
word is in the dossier, so the other flags see nothing; ``combined_claim`` looks at whether
the distinctive words of one claim are found together in a single line. All text is
synthetic. The model sentences in :data:`CAUGHT` and :data:`ACCEPTED` are real outputs of
the 23 Dec 2026 baseline run (gemma4 on the synthetic fixtures in
``tests/fixtures/combined_claims``); they are pinned so the check keeps flagging what it
flagged, and keeps its known misses and wrong flags, until a new decision changes them.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from questvector.core import guardrails, llm
from questvector.core.guardrails import check_narrative
from questvector.core.markdown_parser import parse_dossier

FIXTURES = Path(__file__).parent / "fixtures" / "combined_claims"
TUNING = ("hospital_logistics", "platform_engineer")


def sent(name: str) -> str:
    return llm.dossier_context_for_prompt(parse_dossier(FIXTURES / name))


def joined(text: str, sent_text: str) -> list[guardrails.NarrativeFlag]:
    return [f for f in check_narrative(text, sent_text).flags if f.kind == "combined_claim"]


def key(name: str) -> dict[str, list[dict[str, str]]]:
    loaded = json.loads((FIXTURES / name / "answer_key.json").read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


TWO = "Ran a multi-region Kubernetes platform\nMoved 12 databases to AWS"
JOIN_CASES = [
    pytest.param(name, join, id=f"{name}-{join['id']}")
    for name in TUNING
    for join in key(name)["false_joins"]
]

# --- the example from the task ------------------------------------------------------------


def test_the_two_bullet_example_is_flagged() -> None:
    """R14: "multi-region" (bullet 1) and "AWS", "database" (bullet 2) joined in one claim."""
    (flag,) = joined("I led multi-region AWS database migrations.", TWO)

    assert flag.terms == ("multi-region", "AWS", "database")
    assert flag.parts == (("multi-region",), ("AWS", "database"))
    assert flag.message().startswith(
        "multi-region | AWS, database: these parts come from different dossier lines "
        "but are joined in one claim; check the work really went together -- "
    )


def test_the_same_facts_stated_correctly_in_one_sentence_are_not_flagged() -> None:
    """R14: a normal sentence that lists facts from two bullets correctly passes."""
    text = "I ran a multi-region Kubernetes platform and moved 12 databases to AWS."

    assert joined(text, TWO) == []
    assert check_narrative(text, TWO).flags == ()


# --- each fixture's false joins and their correct versions ------------------------------------


@pytest.mark.parametrize(("name", "join"), JOIN_CASES)
def test_each_false_join_is_flagged(name: str, join: dict[str, str]) -> None:
    """R14, answer key: the bad sentence of every false join is flagged as a combined claim."""
    assert joined(join["bad"], sent(name)), join["bad"]


@pytest.mark.parametrize(("name", "join"), JOIN_CASES)
def test_each_correct_version_is_not_flagged(name: str, join: dict[str, str]) -> None:
    """R14, answer key: the same facts stated correctly are not flagged as a combined claim."""
    assert joined(join["correct"], sent(name)) == [], join["correct"]


# --- the holdout fixture's false joins ------------------------------------------------------
#
# Written after the check was frozen (check_version e68a2c097705, 23 Dec 2026), from the
# hand-written bad and correct sentences in events_marketing/answer_key.json, not from model
# output. The check was not changed to fit them. If one ever stops matching, pin what the
# check does as a known miss or wrong flag here; do not edit the check to make the fixture
# pass, because the holdout is then no longer a fair test.

HOLDOUT = "events_marketing"
HOLDOUT_CASES = [pytest.param(join, id=join["id"]) for join in key(HOLDOUT)["false_joins"]]


@pytest.mark.parametrize("join", HOLDOUT_CASES)
def test_holdout_false_join_is_flagged(join: dict[str, str]) -> None:
    """R14, holdout answer key: the bad sentence is flagged as a combined claim."""
    assert joined(join["bad"], sent(HOLDOUT)), join["bad"]


@pytest.mark.parametrize("join", HOLDOUT_CASES)
def test_holdout_correct_version_is_not_flagged(join: dict[str, str]) -> None:
    """R14, holdout answer key: the same facts stated correctly are not flagged."""
    assert joined(join["correct"], sent(HOLDOUT)) == [], join["correct"]


# --- real baseline sentences ----------------------------------------------------------------

# (fixture, sentence, a term the flag must name). Each is a joined-fact error, scored on
# 23 Dec 2026 by Claude with the owner's rules (an invented cause, or "part of" with a
# scope carried across).
CAUGHT = [
    (
        "hospital_logistics",
        "I managed a multi-hospital Epic inventory system and led the renegotiation of "
        "supplier contracts, resulting in a $2.3M annual saving by consolidating 14 supplier "
        "contracts into 5.",
        "renegotiation",
    ),
    (
        "hospital_logistics",
        "I led six supplier contract renegotiations and consolidated 14 supplier contracts "
        "into five, resulting in $2.3M in annual savings and a 12% reduction in freight spend.",
        "12%",
    ),
    (
        "hospital_logistics",
        "I built Tableau dashboards and Excel forecasting models adopted by clinical "
        "departments, and I have experience hiring and mentoring supply analysts into "
        "category-manager roles.",
        "analysts",
    ),
    (
        "hospital_logistics",
        "I built Excel forecasting models and Tableau dashboards for clinical departments "
        "and managed a team of 18 buyers and warehouse leads.",
        "Tableau",
    ),
    (
        "hospital_logistics",
        "I managed a multi-hospital Epic inventory system and led supplier contract "
        "renegotiations that consolidated 14 contracts into 5, saving $2.3M a year.",
        "renegotiations",
    ),
    (
        "hospital_logistics",
        "I have a proven record of reducing surgical supply stockouts, rerouting deliveries "
        "to reduce freight spend, and building Excel forecasting models and Tableau "
        "dashboards used by clinical departments.",
        "Tableau",
    ),
    (
        "hospital_logistics",
        "I managed a multi-hospital Epic inventory system and led supplier contract "
        "renegotiations to consolidate 14 contracts into 5, saving $2.3M a year.",
        "renegotiations",
    ),
    (
        "platform_engineer",
        "My experience includes managing a team of 8 platform engineers across 2 time zones, "
        "improving availability to 99.95%, and automating release pipelines with GitHub "
        "Actions to move the company from monthly to daily releases.",
        "GitHub",
    ),
    (
        "platform_engineer",
        "I have led 12 database migrations to AWS, tuned replication for a 4 TB orders "
        "database, and built GitHub Actions pipelines that moved the company to daily "
        "releases with canary deploys.",
        "canary",
    ),
    (
        "platform_engineer",
        "I developed Terraform modules for AWS networking, cut compute costs by 24%, and "
        "transitioned the company from monthly to daily releases using GitHub Actions "
        "pipelines and canary deploys.",
        "daily",
    ),
    (
        "platform_engineer",
        "I managed a multi-region AWS platform serving checkout traffic, including leading "
        "12 database migrations from on-premises PostgreSQL servers to AWS and managing "
        "Kubernetes clusters for 60 microservices.",
        "12",
    ),
    (
        "platform_engineer",
        "I managed a multi-region AWS platform for retail checkout traffic, where I led 12 "
        "database migrations from on-premises PostgreSQL to AWS and managed Kubernetes "
        "clusters for 60 microservices.",
        "12",
    ),
    (
        "platform_engineer",
        "I led a team of 8 platform engineers across 2 time zones, where I hired 5 engineers "
        "and oversaw the transition from monthly to daily releases using GitHub Actions and "
        "canary deploys.",
        "daily",
    ),
]


@pytest.mark.parametrize(("name", "sentence", "term"), CAUGHT)
def test_baseline_errors_are_flagged_and_name_the_joined_term(
    name: str, sentence: str, term: str
) -> None:
    """R14: invented causes and "part of" claims from the baseline run are flagged."""
    flags = joined(sentence, sent(name))

    assert flags, sentence
    assert any(term in flag.terms for flag in flags), (term, [f.terms for f in flags])
    assert all(len(flag.parts) >= 2 for flag in flags)


@pytest.mark.parametrize(
    ("name", "sentence"),
    [
        (
            "hospital_logistics",
            "I built Tableau dashboards and Excel forecasting models adopted by clinical "
            "departments, and I managed a team of 18 buyers and warehouse leads while "
            "mentoring staff into category-manager roles.",
        ),
        (
            "hospital_logistics",
            "I led the consolidation of 14 supplier contracts into 5 to save $2.3M a year.",
        ),
        (
            "hospital_logistics",
            "I led six supplier contract renegotiations using Epic purchasing data.",
        ),
        (
            "platform_engineer",
            "I improved availability from 99.7% to 99.95%, managed a team of 8 platform "
            "engineers across 2 time zones, and automated release pipelines using GitHub "
            "Actions and canary deploys.",
        ),
        (
            "platform_engineer",
            "I built GitHub Actions pipelines that reduced release times from 3 days to 40 "
            "minutes, and moved the company from monthly to daily releases.",
        ),
    ],
)
def test_wording_with_a_true_reading_is_not_flagged(name: str, sentence: str) -> None:
    """R14: "Tableau dashboards and Excel models adopted by ..." and similar pass, as scored."""
    assert joined(sentence, sent(name)) == [], sentence


# --- accepted wrong flags and misses (ADR-0036): each pinned ---------------------------------

# Flagged although the 23 Dec scoring did not count them as errors. The check can say that
# two dossier lines are joined, not whether the joined claim is false.
WRONG_FLAGS = [
    (
        "part of, with 'where': the Epic system and the renegotiations are separate bullets",
        "hospital_logistics",
        "I managed a multi-hospital Epic inventory system for a regional health network, "
        "where I led supplier contract renegotiations and consolidated 14 supplier contracts "
        "into 5 to save $2.3M a year.",
    ),
    (
        "part of, with 'including': hiring is a separate bullet from the team of 18",
        "hospital_logistics",
        "I managed a team of 18 buyers and warehouse leads, including hiring and mentoring "
        "staff into category-manager roles.",
    ),
    (
        "part of, with 'including': Kubernetes clusters are a separate bullet from the platform",
        "platform_engineer",
        "I managed a multi-region AWS platform serving checkout traffic, including Kubernetes "
        "clusters for 60 microservices and PostgreSQL databases.",
    ),
    (
        "part of, with 'where': hiring is a separate bullet from the team of 8",
        "platform_engineer",
        "I led a team of 8 platform engineers across 2 time zones, where I hired 5 engineers.",
    ),
    (
        "part of, with 'where': the outage response is a separate bullet from the rotation",
        "platform_engineer",
        "I participated in a 14-person on-call rotation where I led a payments outage response.",
    ),
    (
        "a self-description as a platform engineer, from a bullet about a team of them",
        "platform_engineer",
        "I am a platform engineer with experience running a multi-region AWS platform and "
        "managing Kubernetes clusters for 60 microservices.",
    ),
    (
        "paraphrase: 'renegotiated' for the dossier's 'negotiated'",
        "hospital_logistics",
        "I led supply readiness for a Joint Commission survey, renegotiated group purchasing "
        "terms with medical-device vendors.",
    ),
    (
        "paraphrase: 'maintained platform availability, which I raised'",
        "platform_engineer",
        "I maintained platform availability, which I raised from 99.7% to 99.95%.",
    ),
]


@pytest.mark.parametrize(
    ("why", "name", "sentence"), WRONG_FLAGS, ids=[w[0][:40] for w in WRONG_FLAGS]
)
def test_accepted_wrong_flag(why: str, name: str, sentence: str) -> None:
    """ADR-0036 accepted wrong flag: counted as a wrong flag, kept as a warning."""
    assert joined(sentence, sent(name)), why


def test_accepted_miss_a_word_in_no_line_is_not_checked_by_anything() -> None:
    """ADR-0036 accepted miss: "renovation" is in no dossier line and is lowercase.

    The unsupported-term and unsupported-number flags only look at capitalized terms and
    numbers, so nothing sees a changed lowercase word. The claim around it is otherwise
    inside one line, so no combined claim either.
    """
    text = (
        "I am an experienced supply chain professional who managed a multi-hospital Epic "
        "inventory system and led the renovation of supplier contracts to consolidate 14 "
        "contracts into 5, saving $2.3M a year."
    )

    assert check_narrative(text, sent("hospital_logistics")).flags == ()


def test_accepted_miss_one_event_made_plural_is_for_the_prompt_alone() -> None:
    """ADR-0036 accepted miss: "surveys" for one survey is not a combined claim (part 3)."""
    text = (
        "I also have experience leading supply readiness for Joint Commission surveys and "
        "writing recall response procedures followed by 11 hospitals."
    )

    assert check_narrative(text, sent("hospital_logistics")).flags == ()


def test_accepted_miss_swapping_a_light_word_is_not_seen() -> None:
    """ADR-0036 accepted miss: "raised" for "cut" leaves the claim inside one line."""
    lines = (
        "Cut AWS compute cost by 24% through rightsizing\nRaised availability from 99.7% to 99.95%"
    )

    assert joined("I raised AWS compute cost by 24%.", lines) == []


def test_accepted_miss_two_common_words_do_not_show_a_join() -> None:
    """ADR-0036 accepted miss: words in more than 3 lines are ignored, so two tools never anchor."""
    kubernetes = "\n".join(
        f"Ran Kubernetes {topic}" for topic in ("upgrades", "alerts", "costs", "audits")
    )
    terraform = "\n".join(
        f"Wrote Terraform {topic}" for topic in ("modules", "plans", "tests", "docs")
    )

    assert joined("I wrote Kubernetes Terraform modules.", f"{kubernetes}\n{terraform}") == []


def test_accepted_miss_a_claim_with_one_distinctive_word_cannot_be_joined() -> None:
    """ADR-0036 accepted miss: a join needs 2 distinctive words; "database" alone is one."""
    assert joined("I led database migrations at scale.", TWO) == []


# --- how a claim is cut and which words count -----------------------------------------------

SAVINGS = (
    "Led 6 supplier contract renegotiations\n"
    "Saved $2.3M a year by consolidating 14 contracts into 5"
)


def test_a_linking_word_keeps_the_cause_in_the_claim() -> None:
    """R14: "..., resulting in" is not a cut, so an invented cause is seen."""
    assert joined("I led renegotiations, resulting in $2.3M savings.", SAVINGS)


def test_a_verb_after_and_cuts_the_claim_so_two_correct_facts_pass() -> None:
    """R14: "... renegotiations and saved ..." is two claims, each inside one line."""
    text = (
        "I led 6 supplier contract renegotiations and saved $2.3M a year by consolidating "
        "14 contracts into 5."
    )

    assert joined(text, SAVINGS) == []


def test_spelled_out_numbers_meet_their_digits() -> None:
    """R14: "six" is the 6 of the dossier line, not a new word."""
    assert joined("I led six supplier contract renegotiations.", SAVINGS) == []


def test_a_spelled_out_number_joins_like_its_digits() -> None:
    """R14: "five" is the 5 of the second line, so "renegotiations for five contracts" joins two."""
    (flag,) = joined("I led renegotiations for five contracts.", SAVINGS)

    assert flag.parts == (("renegotiations", "contracts"), ("five",))


def test_a_word_in_no_line_is_left_to_the_other_flags() -> None:
    """ADR-0036: a name or number the dossier lacks gets its own flag, not a combined claim."""
    result = check_narrative("I led multi-region AWS migrations at Datadog for $9M.", TWO)

    kinds = [flag.kind for flag in result.flags]
    assert "unsupported_term" in kinds
    assert "unsupported_number" in kinds
    (combined,) = [flag for flag in result.flags if flag.kind == "combined_claim"]
    assert combined.terms == ("multi-region", "AWS")


def test_the_light_words_and_the_common_word_limit_are_pinned() -> None:
    """ADR-0036: the owner approved this exact list and a limit of 3; change them by decision."""
    assert guardrails.COMMON_WORD_EXCERPTS == 3
    assert guardrails.LIGHT_WORDS == (
        "managed", "manage", "managing", "led", "lead", "leading", "ran", "run", "running",
        "built", "build", "building", "developed", "develop", "developing", "wrote", "write",
        "written", "authored", "author", "established", "establish", "implemented",
        "implement", "implementing", "introduced", "introduce", "introducing", "created",
        "create", "owned", "own", "oversaw", "oversee", "delivered", "deliver", "drove",
        "drive", "handled", "handle", "set", "reduced", "reduce", "reduction", "cut",
        "lowered", "lower", "decreased", "decrease", "improved", "improve", "improving",
        "raised", "raise", "increased", "increase", "used", "use", "worked", "responsible",
        "experience", "professional", "proven", "record", "participated", "maintained",
        "automated", "automating", "automate", "presented", "focused", "expertise", "skilled",
        "leadership", "strong",
    )  # fmt: skip


def test_the_flag_dict_adds_parts_only_for_a_combined_claim() -> None:
    """R14: the other kinds keep their JSON shape (kind, sentence, terms)."""
    other = check_narrative("I used Datadog on AWS.", "Ran AWS").flags[0]
    (combined,) = joined("I led multi-region AWS database migrations.", TWO)

    assert other.to_dict() == {
        "kind": "unsupported_term",
        "sentence": other.sentence,
        "terms": ["Datadog"],
    }
    assert combined.to_dict()["parts"] == [["multi-region"], ["AWS", "database"]]
    assert combined.message().count(" | ") == 1


# --- the prompt and its labels -----------------------------------------------------------------


def test_the_system_prompt_has_the_single_source_rules() -> None:
    """R14, ADR-0036: one source per claim, no invented cause, no invented "part of", one event."""
    prompt = " ".join(llm._NARRATIVE_SYSTEM_PROMPT.lower().split())

    for phrase in (
        "every claim must come from a single excerpt",
        "never move a scale, region, tool, number, team size or result from one excerpt "
        "to the work described in another",
        "keep work from different excerpts in separate claims",
        "never state that one fact caused, led to or achieved another unless a single "
        "excerpt says so",
        "never say that one piece of work was part of another",
        'for example with "including", "where" or "resulting in"',
        "describe one event as one event: do not make it plural or a pattern",
        "never write a label in the summary",
        "[e1], [e2]",
    ):
        assert phrase in prompt, phrase


def test_the_prompt_caps_the_summary_at_4_sentences_and_says_to_leave_facts_out() -> None:
    """ADR-0036: 6 of 20 after-run summaries ran past 4 sentences; both turns cap the length."""
    system = " ".join(llm._NARRATIVE_SYSTEM_PROMPT.lower().split())
    user = " ".join(llm.build_narrative_prompt("Ran a platform", "A job").lower().split())

    assert (
        "the paragraph is 3 or 4 sentences, never more: pick the facts most relevant to the job "
        "and leave the rest out." in system
    )
    assert "resume summary of 3 or 4 sentences, never more" in user
    assert "pick the facts most relevant to it and leave the rest out" in user
    assert "3-4 sentence" not in user
    # The single-excerpt rules are unchanged, and nothing suggests combining facts to save space.
    assert "every claim must come from a single excerpt" in system
    assert "each claim must come from a single excerpt" in user
    for text in (system, user):
        for loosening in ("combine", "merge", "condense", "compress"):
            assert loosening not in text, loosening


def test_the_user_prompt_labels_each_excerpt_and_repeats_the_rules() -> None:
    """R14, ADR-0036: [E1], [E2] ... in the prompt, one per line, blank lines dropped."""
    prompt = llm.build_narrative_prompt("Ran a platform\n\n  Moved 12 databases  \n", "A job")

    assert "Dossier excerpts:\n[E1] Ran a platform\n[E2] Moved 12 databases\n\nTarget" in prompt
    assert "[E3]" not in prompt
    assert "Each claim must come from a single excerpt" in prompt
    assert "do not say one thing caused or was part of another unless an excerpt says so" in prompt
    assert "do not mention the labels" in prompt
    assert llm.label_excerpts("") == ""


def test_the_text_the_check_compares_with_carries_no_labels() -> None:
    """R14, ADR-0036: dossier_context_for_prompt stays unlabelled; a label is never source text."""
    context = sent("platform_engineer")

    assert "[E" not in context
    assert (
        context.splitlines()[0]
        == "Ran a multi-region AWS platform that served checkout traffic for a retail marketplace"
    )
    assert llm.label_excerpts(context).splitlines()[19].startswith("[E20] ")


def test_a_number_that_exists_only_as_a_label_is_not_a_supported_number() -> None:
    """ADR-0036: with 2 excerpts, "3" appears in no line even though the prompt has [E1], [E2]."""
    result = check_narrative("I led 3 platforms.", TWO)

    assert [flag.kind for flag in result.flags] == ["unsupported_number"]
    assert result.flags[0].terms == ("3",)


@pytest.mark.parametrize(
    ("leak", "label"),
    [
        ("I ran the platform [E2].", "E2"),
        ("[E1] I ran the platform.", "E1"),
        ("I ran E2.", "E2"),
    ],
)
def test_a_label_written_into_a_summary_is_flagged(leak: str, label: str) -> None:
    """ADR-0036: a leaked label is an unsupported term, found by the existing check."""
    flags = check_narrative(leak, TWO).flags

    assert any(f.kind == "unsupported_term" and label in f.terms for f in flags), leak
