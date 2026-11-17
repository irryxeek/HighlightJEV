"""Same questions/comparison semantics; one evidence record and derived totals."""
from . import legacy_prompts as legacy
from . import old_value15_prompts as old_value15

RUBRIC = legacy.RUBRIC
COMMON = legacy.COMMON
render = legacy.render

QUESTION_INSTRUCTIONS = """
CONSISTENT VALUE ANSWERS, SAME 1536 OUTPUT-TOKEN LIMIT:
Answer the SAME 15 questions above separately for EACH candidate: O1-3,I1-3,E1-3,A1-3,S1-3. Preserve the same meaning of s=visibly supported, c=positive counterevidence, u=evidence insufficient, n=genuinely inapplicable. No positive dimension or winner is required. Do not use n merely because evidence is absent; uncertainty is not counterevidence. The shared instruction not to fill all dimensions prohibits invented positives, not recording the required questions.
Use this compact source-linked format, which replaces only the common instruction's output layout. For each candidate output q FIRST, then state,observation,frames,facts,reason_check,missing. q contains exactly O,I,E,A,S; each value is an array of the three answers in question order:
1: [state,[frame_IDs],visible_proposition_or_gap]. This is the single observation record named SIDE.DIMENSION1, for example A.O1. State the specific participant and action/state being judged, not a generic label. For s/c, 1-2 supplied images are required with OWN LOCAL image FIRST; own context can be second, but cannot alone prove a local action. A supplied text-only fact cannot replace a visible image. u/n may have empty references.
2: [state,"SIDE.DIMENSION1",contribution_or_gap]. Reference exactly that dimension's question 1, e.g. A.O1, and judge the SAME proposition. Its frame evidence is inherited, so do not repeat or change it. A definite s/c answer requires question 1=s. Do not substitute a visible ongoing action for an unconfirmed outcome, or switch from one diagnostic claim to another procedural step. When the premise is unresolved answer u; n is only genuine inapplicability.
3: [state,comparator_frame_ID_or_empty,basis_or_gap]. Your own source is inherited from the FIRST local image of question 1. For s/c cite one DISTINCT supplied comparator: own context OR the other candidate's local image. Keep the original question's relative meaning and name the concrete compared detail. Positive s requires questions 1 and 2=s. Negative c requires question 1=s and question 2 either s or c: an observed routine contribution may lack priority without first being a positive highlight. A u/n premise cannot become a negative relative judgment. For u/n use an empty comparator string. Context-relative evidence can answer question 3 but cannot alone justify a winner against the other candidate.
Each basis/gap is 2-6 words, at most 40 characters. These are concise evidence labels, not private reasoning. All 30 answers are required, including uncertainty and inapplicability. No numeric value score is requested.
Do NOT emit contribution or why as independent candidate fields. The program derives overall contribution from the question-2 answers: any supported contribution gives supported, provided its local evidence overlaps that candidate's event frames; at least one c with all remaining dimensions c/n gives contradicted; otherwise insufficient. Unknown in one dimension does not erase another supported dimension, and no positive answer alone is not counterevidence. Keep event state separate from value: merely seeing an event does not establish its contribution. Preserve the common event observation and old-reason checks; event frames still refer to that explicit observation, not arbitrary replacement evidence. Keep observation/missing within 64 characters, and name missing evidence if the event or old reason is uncertain.
comparison has exactly verdict,support,basis,missing. Its verdict keeps the SAME A/B/tie/insufficient/incomparable meanings and SAME viewing criteria as above. For A/B, support must name ONE existing positive question-3 record of the winner, e.g. A.A3, whose comparator is the OTHER candidate's local image. The program expands that record's exact two frame IDs into comparison evidence; do not enter frame IDs again or invent a second basis. For tie/insufficient/incomparable use support=""; event frame references are retained by the program. Keep basis/missing within 80 characters; insufficient must state the gap. Neither an unsupported old reason nor an unobservable dimension deletes a candidate. Do not force a winner or change the relative comparison standard to fill this format.
Return compact JSON, no indentation or additional fields. Five groups of three answers are still fifteen questions per side, in one model response.
"""

DETAIL = legacy.DETAIL + QUESTION_INSTRUCTIONS


def prompt(pair, arm):
    if arm == 'C_verify':
        return legacy.prompt(pair, arm)
    if arm == 'V_old':
        return old_value15.prompt(pair, 'V_verify')
    if arm != 'V_verify':
        raise ValueError('Unknown verifier arm')
    return legacy.prompt(pair, 'C_verify').replace(
        '\nFIXED CANDIDATES:', DETAIL+'\nFIXED CANDIDATES:', 1)
