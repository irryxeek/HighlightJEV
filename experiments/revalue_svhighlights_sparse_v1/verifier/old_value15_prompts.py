"""C is byte-identical; V adds explicit source-bound answers to all 15 questions."""
from . import legacy_prompts as legacy

RUBRIC = legacy.RUBRIC
COMMON = legacy.COMMON
render = legacy.render

QUESTION_INSTRUCTIONS = """
EXPLICIT VALUE ANSWERS, SAME 1536 OUTPUT-TOKEN LIMIT:
In EACH candidate A and B, add q with exactly O1,O2,O3,I1,I2,I3,E1,E2,E3,A1,A2,A3,S1,S2,S3, in that order. Answer all 15 questions (30 total) separately; do not omit an unobservable or irrelevant dimension. An answer is the compact array [state,[frame_IDs],brief_basis_or_gap]. Use s=visibly supported, c=positive counterevidence to that question, u=evidence insufficient, n=question genuinely inapplicable. Keep the brief basis/gap to 2-6 words (at most 40 characters). It is a concise evidence label, not private reasoning. Never use n merely because evidence is missing. Do not assume any dimension must be positive. The common instruction not to fill all dimensions prohibits invented positives; it does not permit omitting these question records.
For s/c, cite 1-2 supplied frame IDs with the candidate's OWN LOCAL image FIRST; missing frames or a text-only fact cannot be counterevidence. Questions 1 and 2 can additionally cite that candidate's supplied context, but context alone proves no local action. For a definite question 3, cite TWO different frames in order: own local first, then another observed reference (the other candidate's local image, or own context). Name the concrete compared detail. To justify an A/B winner, at least one s answer to its question 3 must compare both candidates' LOCAL images, agreeing with comparison.A_frames/B_frames. A difference against context alone does not establish the pair winner. Unknown or inapplicable answers may have empty references but must name the gap or scope reason.
Within each dimension, a definite contribution answer (question 2 s/c) requires question 1=s. A definite relative answer (question 3 s/c) requires questions 1 and 2=s. Use u for unresolved prerequisites and n only for a genuinely irrelevant question; never turn uncertainty into c. Unknown in one dimension does not veto a different supported dimension. c to question 3 means this contribution has no supported priority over the cited comparison, not that the event has no value.
Overall contribution=supported requires at least one question 2=s whose own-local evidence overlaps the candidate's frames. Overall contribution=contradicted requires at least one question 2=c and ALL other question 2 answers in c/n, with no s or u. A negative dimension does not resolve another dimension's missing evidence: any question 2=u keeps the overall contribution insufficient unless another question 2=s establishes a positive contribution. Lacking positives is insufficient without counterevidence. Neither an unsupported old selection reason nor an unobservable value question alone deletes a candidate. Preserve the original observation/contribution/reason_check and comparison fields. Keep observation, why and missing within 64 characters each; comparison basis/missing within 80. Use compact JSON with no indentation and no extra fields or numeric value score. Keep empty optional fact references if unnecessary. Report insufficient, tie or incomparable when appropriate; do not force a winner to fill this schema.
"""

# The old five-dimensional rubric remains unchanged as a substring.
DETAIL = legacy.DETAIL + QUESTION_INSTRUCTIONS


def prompt(pair, arm):
    if arm == 'C_verify':
        return legacy.prompt(pair, arm)
    if arm != 'V_verify':
        raise ValueError('Unknown verifier arm')
    return legacy.prompt(pair, 'C_verify').replace(
        '\nFIXED CANDIDATES:', DETAIL + '\nFIXED CANDIDATES:', 1)
