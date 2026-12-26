"""ChatGPT arranging MIDI files: the composer (duet.songwriter.compose.chatgpt), the
conversation that keeps the piece's tune (arranging.arrange), the hourly budget
(duet.studio.api.arranger) and MIDI import choosing it (POST /v1/songs/try)."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from duet.music.song import MAX_LEVEL
from duet.songwriter.compose.arranging import (
    ARRANGING,
    ARRANGING_STYLE,
    EXCERPT_BARS,
    arrange,
    arranged_part,
)
from duet.songwriter.compose.chatgpt import KEY, ChatGPTComposer
from duet.songwriter.compose.composer import ComposerError, ComposerRefused, ComposerUnavailable
from duet.songwriter.compose.draft import DRAFT_SCHEMA, song_to_draft
from duet.songwriter.compose.faithful import clashes, rests_lost, tune_kept
from duet.songwriter.compose.lengths import held_as_written
from duet.songwriter.excerpt import opening
from duet.songwriter.midi_io import read_with_tune
from duet.studio.api.app import create_app
from duet.studio.api.arranger import GUIDES, Arranger, guides
from duet.studio.api.budget import HOUR_S
from duet.studio.api.codecs import new_store
from helpers import GOOD, ROOT, ScriptedComposer, draft, make_song
from test_api import midi_file
from test_arrange_midi import tracks
from test_excerpt import phrases

# The OpenAI Responses API as ChatGPTComposer uses it ------------------------------------


def response(*parts, status="completed", reason=None):
    return SimpleNamespace(
        status=status,
        incomplete_details=SimpleNamespace(reason=reason),
        output=[SimpleNamespace(type="reasoning"), SimpleNamespace(type="message", content=parts)],
    )


def text(t):
    return SimpleNamespace(type="output_text", text=t)


class FakeOpenAI:
    def __init__(self, answer):
        self.answer, self.kwargs = answer, None
        self.responses = SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        self.kwargs = kwargs
        return self.answer


def test_chatgpt_answers_with_the_draft_in_its_schema():
    client = FakeOpenAI(response(text('{"title": '), text('"x"}')))
    composer = ChatGPTComposer(client, model="m")
    messages = [{"role": "user", "content": "arrange"}]
    assert composer.write("be a composer", messages) == '{"title": "x"}'
    sent = client.kwargs
    assert (sent["model"], sent["instructions"], sent["input"]) == ("m", "be a composer", messages)
    assert sent["text"]["format"]["schema"] is DRAFT_SCHEMA
    assert sent["text"]["format"]["strict"] is True
    assert "reasoning" not in sent  # the model's own effort, unless asked


def test_chatgpt_thinks_as_hard_as_asked():
    client = FakeOpenAI(response(text("{}")))
    ChatGPTComposer(client, model="m", effort="high").write("s", [])
    assert client.kwargs["reasoning"] == {"effort": "high"}


@pytest.mark.parametrize(
    "answer, error",
    [
        (response(SimpleNamespace(type="refusal", refusal="no")), ComposerRefused),
        (response(text("{"), status="incomplete", reason="max_output_tokens"), ComposerError),
        (response(), ComposerError),
    ],
)
def test_chatgpt_without_a_whole_answer_says_why(answer, error):
    with pytest.raises(error):
        ChatGPTComposer(FakeOpenAI(answer)).write("s", [])


def test_chatgpt_without_its_secret_is_unavailable(monkeypatch):
    monkeypatch.delenv(KEY, raising=False)
    with pytest.raises(ComposerUnavailable, match=KEY):
        ChatGPTComposer()


def test_the_command_line_composes_with_chatgpt(tmp_path, monkeypatch, capsys):
    from duet.songwriter.compose import chatgpt
    from duet.studio import cli

    class Stub(ChatGPTComposer):
        def __init__(self, model=None):
            super().__init__(FakeOpenAI(response(text(GOOD))), model)

    monkeypatch.setattr(chatgpt, "ChatGPTComposer", Stub)
    out = tmp_path / "tiny.mid"
    assert cli.main(["compose", "a tiny tune", str(out), "--bars", "2"]) == 0
    assert out.exists() and "2 bars in 1 round(s)" in capsys.readouterr().out


# Arranging keeps the piece's tune ---------------------------------------------------------

ROBOT = [(1, 1, 2, "E5"), (1, 3, 2, "G5"), (2, 1, 4, "C6")]
PIANIST = [(1, 1, 4, "C4"), (2, 1, 4, "E4")]
WRITTEN = make_song(robot=ROBOT, pianist=PIANIST, tempo=100.0, title="Test")  # GOOD, as written
OFF_THE_TUNE = draft([(1, 2, 2, "E5"), (2, 2, 2, "G5")], PIANIST)  # late, and no C6


def test_the_tune_is_kept_in_any_part_octave_or_key():
    assert tune_kept(WRITTEN, WRITTEN) == 1.0
    up_a_tone = make_song(
        pianist=[
            (b, bt, d, p.replace("E", "F#").replace("C", "D").replace("G", "A"))
            for b, bt, d, p in ROBOT
        ]
    )
    assert tune_kept(WRITTEN, up_a_tone) == 1.0
    assert tune_kept(
        WRITTEN, make_song(robot=[(1, 2, 2, "E5"), (2, 2, 2, "G5")], pianist=PIANIST)
    ) == pytest.approx(1 / 3)


def test_an_arrangement_that_keeps_the_tune_is_taken_at_once():
    composer = ScriptedComposer(GOOD)
    result = arrange(WRITTEN, composer, difficulty=1)
    assert result.rounds == 1
    assert "Test" in composer.calls[0][1][0]["content"]  # the piece, as written


def test_an_arrangement_has_the_piece_s_title_not_the_composer_s():
    meta = WRITTEN.meta.model_copy(update={"title": "Morning_song"})
    piece = WRITTEN.model_copy(update={"meta": meta})
    assert arrange(piece, ScriptedComposer(GOOD)).song.meta.title == "Morning_song"


def test_an_arrangement_that_drops_the_tune_is_sent_back():
    composer = ScriptedComposer(OFF_THE_TUNE, GOOD)
    result = arrange(WRITTEN, composer, difficulty=1)
    assert result.rounds == 2
    assert any("keeps 33% of the piece's tune" in problem for problem in result.feedback[0])


# Over a held C4 and E4, F5 is a semitone from E4 and B5 a major seventh from C4.
CLASHING = draft([(1, 1, 2, "B5"), (1, 3, 2, "G5"), (2, 1, 2, "F5"), (2, 3, 2, "C6")], PIANIST)


def test_a_robot_note_that_clashes_with_the_piano_is_found():
    song = make_song(
        robot=[(1, 1, 2, "B5"), (1, 3, 2, "G5"), (2, 1, 2, "F5"), (2, 3, 2, "C6")],
        pianist=PIANIST,
    )
    assert [(e.bar, e.beat) for e in clashes(song)] == [(1, 1), (2, 1)]
    assert clashes(WRITTEN) == []


def test_an_arrangement_whose_robot_clashes_with_the_piano_is_sent_back():
    composer = ScriptedComposer(CLASHING, GOOD)
    result = arrange(WRITTEN, composer, difficulty=1)
    assert result.rounds == 2
    assert any(
        "2 robot notes clash with the piano notes sounding with them" in problem
        and "bar 1 beat 1, bar 2 beat 1" in problem
        for problem in result.feedback[0]
    )


# The piano's tune, over WRITTEN's: E5 for two beats, G5 for two, C6 for four.
CLICKED = [(1, 1, 0.1, "E5"), (1, 3, 0.1, "G5"), (2, 1, 0.1, "C6")]


def held(pianist, robot=((1, 1, 1, "C5"),), level=2):
    """How many beats each piano note lasts, in order, with the tune held as WRITTEN's."""
    duet = make_song(robot=list(robot), pianist=pianist)
    after = held_as_written(WRITTEN, duet, level)
    assert [(e.part, e.bar, e.beat, e.pitch) for e in after.events] == [
        (e.part, e.bar, e.beat, e.pitch) for e in duet.events
    ]
    return [e.dur for e in after.part_events("pianist")]


def test_tune_notes_the_composer_cuts_short_are_held_as_written():
    assert held(CLICKED) == [2, 2, 4]
    up_a_tone = [(1, 1, 0.1, "F#4"), (1, 3, 0.1, "A4"), (2, 1, 0.1, "D5")]
    assert held(up_a_tone) == [2, 2, 4]


def test_a_note_long_enough_or_not_the_tune_s_keeps_its_length():
    assert held([(1, 1, 1, "E5"), (1, 2, 0.1, "D5"), *CLICKED[1:]]) == [1, 0.1, 2, 4]


def test_the_accompaniment_is_not_the_tune_though_it_is_its_note_in_another_octave():
    under = [(1, 1, 2, "E5"), (1, 1, 0.5, "E4"), (1, 3, 0.5, "G2")]  # the robot has the G5
    assert sorted(held(under, robot=[(1, 3, 2, "G5")], level=5)) == [0.5, 0.5, 2]


def test_a_tune_note_is_held_until_the_piano_needs_the_key_or_the_hand():
    again = [*CLICKED, (2, 2, 0.5, "C6")]
    assert held(again, level=5) == [2, 2, 1, 0.5]
    fill = [*CLICKED, (2, 3, 0.5, "E5")]
    assert held(fill) == [2, 2, 2, 0.5]  # one note at a time at level 2
    assert held(fill, level=3) == [2, 2, 4, 0.5]  # two at once


def test_a_tune_note_is_held_until_a_bottle_clashes_with_it():
    assert held(CLICKED, robot=[(2, 1, 1, "E5"), (2, 4, 1, "B5")]) == [2, 2, 3]


def test_a_note_held_to_the_robot_s_does_not_clash_with_it():
    """At 79 bpm its end, in seconds, comes out a hair after the robot's start."""
    source = make_song(robot=[(22, 4.5, 2, "B5")], pianist=PIANIST, tempo=79.0)
    duet = make_song(robot=[(23, 1, 0.5, "F5")], pianist=[(22, 4.5, 0.1, "B5")], tempo=79.0)
    after = held_as_written(source, duet, 2)
    assert [e.dur for e in after.part_events("pianist")] == [0.5]
    assert not clashes(after)


def test_the_composer_is_given_the_tune_as_a_line_and_the_piece_stays_as_written():
    sung = make_song(robot=[(1, 1, 2.05, "E5"), (1, 3, 2, "G5"), (2, 1, 4, "C6")], pianist=PIANIST)
    part = arranged_part(sung)
    assert [e.dur for e in part.part_events("robot")] == [2, 2, 4]
    assert part.part_events("pianist") == sung.part_events("pianist")
    assert sung.part_events("robot")[0].dur == 2.05


# Two bars before the tune: C and E, then F and A, under a song that starts in bar 3.
INTRO = [(1, 1, 2, "C3"), (1, 3, 2, "E3"), (2, 1, 2, "F3"), (2, 3, 2, "A3"), (3, 1, 4, "C3")]
SONG = make_song(robot=[(3, 1, 2, "E5"), (3, 3, 2, "G5")], pianist=INTRO, title="Test")
SUNG = [(3, 1, 2, "E5"), (3, 3, 2, "G5")]


def lost(pianist, robot=((3, 1, 1, "C5"),)):
    return rests_lost(SONG, make_song(robot=list(robot), pianist=[*pianist, *SUNG]))


def test_what_the_piece_plays_where_its_tune_rests_is_kept_in_any_octave():
    assert lost([(1, 1, 2, "C4"), (1, 3, 2, "E4"), (2, 1, 2, "F5")]) == []


def test_other_notes_or_none_where_the_tune_rests_are_not_the_piece():
    assert lost([(1, 1, 2, "E4"), (1, 3, 2, "G4")]) == [1, 2]  # the tune early, then nothing
    kept = [(1, 1, 2, "C4"), (2, 1, 2, "F4")]
    assert lost(kept, robot=[(1, 1, 1, "D5"), (2, 1, 1, "C5")]) == [1, 2]  # the bottles' too


def test_an_arrangement_that_makes_up_the_introduction_is_sent_back():
    robot = [(1, 1, 1, "C5"), (2, 1, 1, "F5"), (3, 1, 1, "C5")]
    early = draft(robot, [(1, 1, 2, "E4"), (1, 3, 2, "G4"), (2, 1, 2, "E4"), *SUNG])
    kept = draft(robot, [(1, 1, 2, "C4"), (1, 3, 2, "E4"), (2, 1, 2, "F4"), *SUNG])
    result = arrange(SONG, ScriptedComposer(early, kept), difficulty=5)
    assert result.rounds == 2
    assert any("in bars 1, 2 the tune rests" in problem for problem in result.feedback[0])


def test_of_drafts_that_never_pass_the_one_with_the_fewest_problems_is_played():
    nearly = draft([(1, 1, 1, "C5"), (3, 1, 1, "C5")], SUNG)  # no introduction
    worse = draft([(1, 1, 1, "D5"), (3, 1, 1, "F5")], [(1, 1, 2, "D4"), SUNG[0]])  # nor its tune
    result = arrange(SONG, ScriptedComposer(nearly, worse), difficulty=5, max_rounds=1)
    assert [len(problems) for problems in result.feedback] == [1, 3]
    assert len(result.song.part_events("pianist")) == len(SUNG)


def test_the_accompaniment_is_held_as_written_too():
    clicked = [(1, 1, 0.1, "C3"), (1, 3, 0.1, "E3"), (2, 1, 0.1, "D3")]
    duet = make_song(robot=[(3, 1, 1, "C5")], pianist=[*clicked, *SUNG])
    after = held_as_written(SONG, duet, 5)
    assert [e.dur for e in after.part_events("pianist")] == [2, 2, 0.1, 2, 2]  # D3: not the piece's


def test_an_arrangement_has_its_tune_held():
    clicked = draft([(1, 1, 1, "C5"), (2, 1, 1, "C5")], CLICKED)
    result = arrange(WRITTEN, ScriptedComposer(clicked), difficulty=3)
    assert [e.dur for e in result.song.part_events("pianist")] == [2, 2, 4]


def test_an_arrangement_is_asked_for_both_hands_and_shown_the_guides():
    composer = ScriptedComposer(GOOD)
    shown = guides(ROOT / "examples")
    arrange(WRITTEN, composer, difficulty=1, guides=shown)
    asked = composer.calls[0][1][0]["content"]
    assert "Pianist range: C2 to C7." in asked and "a light left hand" in asked
    assert "The piano plays the whole tune" in asked and "The robot never plays the tune" in asked
    assert "Who leads with the melody" not in asked  # the instructions say who has the tune
    assert ARRANGING in asked and ARRANGING_STYLE in composer.calls[0][0]
    assert all(g.meta.title in asked for g in shown) and len(shown) == len(GUIDES)


TUNE = [60, 62, 64, 65, 67, 65, 64, 62]


def test_of_a_piece_too_long_to_arrange_its_opening_is_and_the_piece_stays_whole():
    """65 bars: the composer is given it to a bar that comes home, and the result says so."""
    long = phrases(65, home=range(4, 65, 4))
    composer = ScriptedComposer(*[song_to_draft(opening(long, EXCERPT_BARS))] * 4)
    result = arrange(long, composer, difficulty=5)
    assert "Length: 32 bars." in composer.calls[0][1][0]["content"]
    assert result.opening_of == long.bar_count == 65


def test_the_tune_the_composer_is_given_is_the_one_found_not_the_top_line():
    """A tune under a high accompaniment: it is the bot's part of the piece as given."""
    piece, _ = read_with_tune(tracks(100, only=[(i, 1, p) for i, p in enumerate(TUNE)]))
    assert [e.pitch for e in piece.part_events("robot")] == TUNE
    source = make_song(robot=[(1, 1, 1, "C4")], pianist=[(1, 1, 1, "G6")])
    assert tune_kept(source, make_song(pianist=[(1, 1, 1, "C5")])) == 1.0


# Its budget an hour ------------------------------------------------------------------------


def test_chatgpt_arranges_at_most_its_budget_an_hour():
    now = [0.0]
    arranger = Arranger(lambda _: ScriptedComposer(GOOD), per_hour=1, now_s=lambda: now[0])
    arranger.arrange(WRITTEN, 1)
    with pytest.raises(ComposerUnavailable, match="1 files in the last hour"):
        arranger.arrange(WRITTEN, 1)
    now[0] = HOUR_S
    assert arranger.arrange(WRITTEN, 1).rounds == 1


# MIDI import choosing ChatGPT --------------------------------------------------------------


def tried_by(composer, written=WRITTEN):
    client = TestClient(create_app(store=new_store(), arranger=Arranger(composer)))
    tried = client.post(
        "/v1/songs/try", files=midi_file(written, "Test.mid"), data={"split": "chatgpt"}
    )
    assert tried.status_code == 200, tried.text
    return tried.json()


def test_a_midi_file_can_be_arranged_by_chatgpt():
    view = tried_by(lambda _: ScriptedComposer(GOOD))
    assert "arranged by ChatGPT (1 round)" in view["report"]["warnings"]
    assert view["report"]["arranger"] == "ChatGPT (1 round)"
    assert view["report"]["opening_of"] is None  # the whole of it


def test_a_long_midi_file_s_duet_says_it_is_only_the_opening():
    long = phrases(65, home=range(4, 65, 4))
    draft = song_to_draft(opening(long, EXCERPT_BARS))
    view = tried_by(lambda _: ScriptedComposer(*[draft] * 4), long)
    assert (view["bars"], view["report"]["opening_of"]) == (32, 65)


def test_without_chatgpt_a_midi_file_is_arranged_by_the_rules():
    def unavailable(_effort):
        raise ComposerUnavailable("ChatGPT is not set up here")

    view = tried_by(unavailable)
    assert "arranged by the rules: ChatGPT is not set up here" in view["report"]["warnings"]
    assert view["report"]["arranger"] == "the rules: ChatGPT is not set up here"
    assert view["song"]["parts"]["pianist"]["role"] == "melody"  # the rules' duet: the tune


def test_a_duet_for_play_is_asked_for_at_no_level_the_tune_sets_it():
    composer = ScriptedComposer(GOOD)
    Arranger(lambda _: composer).arrange(WRITTEN)
    assert (
        f"Pianist difficulty level {MAX_LEVEL} of {MAX_LEVEL}" in composer.calls[0][1][0]["content"]
    )
