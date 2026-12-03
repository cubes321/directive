# LLM commander behaviour review

30 September 2026

## Assessment

The recorded responses support the concern that commanders disregard clear player directives too readily. Occasional, believable insubordination is central to the game, but several examples look like unreliable decision-making rather than a well-calibrated expression of personality.

My strongest recommendation is to establish obedience as the normal behaviour, make departures explicit, and measure obedience separately from valid JSON and independence from staff advice. I would try those changes before changing models or sampling temperature.

This review involved reading source code, configuration, and existing logs. I did not run the game, tests, analysis scripts, or model requests. No proposed change has been tested. This report is the only file created for this request.

## What the logs establish

The three newest run directories inspected contain the following recorded order outcomes:

| Run | Recorded order responses | Outcomes | Model |
|---|---:|---|---|
| `run-20260930-205738` | 54 | All `ok` | `qwen/qwen3.5-9b` |
| `run-20260930-203920` | 72 | All `ok` | `qwen/qwen3.5-9b` |
| `run-20260930-203058` | 79 | All `ok` | `qwen/qwen3.5-9b` |

These 205 recorded order responses passed the application's parsing and order validation on their first attempt. That establishes legal, usable order output for these records; it does not establish obedience, tactical competence, truthful dispatches, or the absence of failures elsewhere. Staff reports and conversations are not included in that count.

The two newest runs explicitly granted commanders a “Free hand.” They are therefore weak evidence for excessive disobedience. The more useful examples below come from `run-20260930-203058`, which contains specific instructions.

### Clear departures from directives

| Commander and turn | Directive | Original model orders | Assessment |
|---|---|---|---|
| Kluge, week 2 | Hold Baranovichi; do not follow Guderian into Minsk. | VII Corps attacks Minsk; IX moves to Slonim. | Directly contradicts the prohibition and orders both corps out of Baranovichi. |
| Weichs, week 5 | Hold Minsk with both corps. | XXXV and LIII both advance to Borisov. | An unambiguous departure from a feasible hold order. Both corps were already in Minsk, fully supplied and almost fully organised. |
| Weichs, week 7 | Hold current lines and recover, agreeing with his own request. | XXXV attacks Bobruisk; LIII advances to Polotsk. | Particularly revealing: the briefing includes his own recent proposal for a week's pause, yet the orders reject it. |

Evidence files:

- [Kluge, week 2](logs/run-20260930-203058/campaign/turn02_kluge_1790796764814494200.json)
- [Weichs, week 5](logs/run-20260930-203058/campaign/turn05_weichs_1790796933453875800.json)
- [Weichs, week 7](logs/run-20260930-203058/campaign/turn07_weichs_1790797030888296200.json)

These departures exist in `attempts[0].response`. They were not introduced by repair, salvage, or the engine's garrison rule. Later engine intervention may change what physically happens, but it does not explain the original choices.

The model sometimes recognises that it is disobeying. Weichs's week-7 dispatch explicitly acknowledges acting against the hold order. That makes the problem more specific than simply missing the directive: the prompt permits the model to rationalise rejecting it.

There are also obedient responses in this run, including Hoth's week-7 orders to rest XXXIX and attack Vitebsk with LVII, and Strauss's week-9 hold orders. I have not calculated a campaign-wide disobedience percentage. Doing so fairly requires distinguishing feasible orders, partial compliance, tactical adaptation, and deliberate refusal.

## Likely contributors

### 1. The system prompt gives excessive permission to reinterpret orders

In [commanders/prompts.py](commanders/prompts.py), `build_system_prompt` ends with:

> A directive from your superior is context, not a script: obey it as this commander would - which may mean exceeding it, interpreting it liberally, or following it to the letter, depending on who you are.

This establishes discretion without establishing that obedience is the default or that overriding an explicit prohibition is exceptional. The persona prompt also asks that character traits drive decisions. Those instructions are much more prominent as behavioural rules than any limit on insubordination.

My opinion: this is the first thing to change. The current prompt asks the model to perform a strong personality and leaves it to invent the acceptable frequency of disobedience.

That is particularly problematic for Kluge and Weichs. Kluge's biography says he executes directives to the letter; Weichs is described as cooperative and professionally balanced. Their observed behaviour suggests that the general licence to improvise can overwhelm the intended distinctions between commanders.

### 2. Staff suggestions compete with the player's directive

In [commanders/briefing.py](commanders/briefing.py), `_staff_options` prioritises attacks on spotted enemies, then advances into enemy ground, with a hold option appended. It does not consult the player's directive.

Kluge's week-2 briefing therefore says both “do not follow him into Minsk” and, as the first staff suggestion for VII Corps, “attack Minsk.” The model chooses that attack.

My opinion: the staff is supplying a competing operational agenda. A label saying suggestions are optional may be insufficient when the list gives concrete actions and the directive appears much earlier in the briefing.

This is not the whole explanation. Weichs's week-5 advance to Borisov was not one of his bullet-point staff suggestions, although it was in the legal range list. Removing the first-option bias alone will not solve every failure.

### 3. Orders precede the explanation of the decision

The order schema in [commanders/prompts.py](commanders/prompts.py) presents `orders`, then `dispatch`, then `reasoning`. The current local configuration also sets `reasoning_effort = "none"`.

My hypothesis: where the backend emits fields in this order, the model may commit to a plausible military action before explicitly reconciling it with the directive. The later prose can then become a justification for the action already chosen.

This is a hypothesis, not a proven account of the model's internal process. Field order also depends on backend behaviour. The existing staff-assessment schema provides a useful precedent for testing decision information before an outcome, but its reported success does not prove the same intervention will fix commander obedience.

### 4. Invented military necessities provide excuses for disobedience

Weichs's week-5 explanation argues that holding Minsk would expose vital railheads to encirclement and that moving both corps to Borisov secures the supply route. The briefing does not establish those claimed necessities. The week-7 dispatch invokes a higher directive for speed that is not supplied as an operative instruction in that request.

My opinion: a departure should require a reason grounded in supplied facts. Otherwise a model can manufacture a threat or invoke an imagined superior order whenever it wants to advance.

Historical personality can shape judgement and rhetoric without granting invented information operational authority.

### 5. Current measurements do not capture the user's problem

The order validator checks legality: ownership of corps, valid postures, and reachable objectives. It does not check whether the chosen action follows the player's intention.

[commanders/divergence.py](commanders/divergence.py) measures departure from staff suggestions. That is useful for detecting mechanical selection of the first option, but it is not an obedience metric. Choosing a legal destination outside the staff suggestions can still directly violate a clear player order.

My opinion: keep validity and staff divergence, but add a separate measure of directive adherence. Otherwise tuning can improve the reported numbers while making the game less controllable.

## Experiments I recommend, in order

### Experiment 1: Establish a clear default and an exceptional departure rule

Replace the broad permission at the end of the system prompt with wording along these lines:

> Execute your superior's current directive by default. Your personality shapes how you carry it out, the risks you accept, and how you report your concerns. Deliberate disobedience is exceptional. Depart only for a specific, compelling reason grounded in the supplied situation and consistent with your character. If you depart, identify the exact instruction you override and the evidence for doing so. Staff options are suggestions subordinate to the directive. An order to hold is a valid mission even when an attack is available.

Preserve differences between commanders: Guderian should have more latitude than Strauss. Avoid making every character equally compliant or equally rebellious.

Expected benefit: a better balance between player control and personality. Main risk: reducing interesting initiative too far. Measure both obedience and the quality of the remaining departures.

### Experiment 2: Express the decision before issuing corps orders

Test an output structure that first records:

1. A short summary of the directive's concrete requirements.
2. A decision: `obey`, `adapt`, or `disobey`.
3. The exact departure and a short, fact-based reason, if any.
4. The corps orders.
5. The in-character dispatch, consistent with those orders.

This should be a compact decision record, not a lengthy reasoning essay. The declared label must not be accepted as proof of compliance: compare it with the actual corps orders. A model can label a departure “adapt” and still abandon the central mission.

Initially log this information without forcing obedience in the engine. That preserves the opportunity to see whether the prompt produces meaningful judgement.

### Experiment 3: Reduce competing staff advice

Start with the simple version: present legal possibilities neutrally and explicitly state that they are not recommendations. Compare that with a version that places a directive-compatible action first, where it can be identified reliably.

Do not restrict the legal schema to staff suggestions or automatically remove every disobedient move. The game needs room for exceptions, and legal reachability should remain consistent with the engine validator.

A neutral list is the smaller intervention. Ranking options against unrestricted player prose introduces its own interpretation problem and should not be hidden inside a supposedly simple fix.

### Experiment 4: Evaluate obedience on recorded decisions

Build a small fixed evaluation set from existing requests. Include clear hold orders, named objectives, explicit prohibitions, feasible intermediate moves toward distant objectives, free-hand directives, and genuinely difficult orders where adaptation is reasonable.

For each response, record separately:

- Whether it obeys the concrete requirements.
- Whether any departure is acknowledged and supported by supplied facts.
- Whether behaviour fits the particular commander.
- Whether the dispatch accurately describes the issued orders.
- Whether the orders are legal and usable.

Compare original model output with the directive before considering engine overrides. Then separately record what the engine actually executed.

Use repeated samples and change one factor at a time. Reuse the same recorded situations so improvements are not confused with a different campaign position. No such evaluation was run for this review.

### Experiment 5: Compare model capability only after isolating the prompt effects

If clear, feasible hold orders still fail after the first experiments, compare the current model with another available model on exactly the same requests. A larger or different model may understand the situation better, but it may also become more eloquent at justifying disobedience.

Treat enabling reasoning as a separate experiment with a latency cost to measure. Do not assume it fixes the behavioural contract. Likewise, a lower temperature might make the same wrong choice more consistent rather than more obedient.

## What I would avoid initially

- Increasing timeouts or concurrency to address this symptom. The cited failures contain complete, valid responses that choose the wrong behaviour.
- Forcing all orders to match the player's directive. That would erase the intended occasional insubordination.
- Using a bare random disobedience roll as the first solution. It controls frequency but can produce arbitrary refusal without a believable reason.
- Treating confident military prose as evidence of sound judgement.
- Scoring every off-menu choice as successful personality expression.
- Bundling prompt, schema, staff options, temperature, and model changes into one trial; the result would be difficult to interpret.

If a predictable disobedience frequency ultimately becomes a design requirement, a separate, seeded behavioural policy could be considered. That would be a larger design choice requiring explicit rules for when and why refusal is allowed, rather than a prompt tweak.

## Recommended first step

Test only the revised obedience-default wording against the Kluge and Weichs cases above, plus compliant and free-hand controls. If it materially improves obedience while preserving credible character differences, broaden the sample. If it does not, test the explicit decision structure next.

The key distinction is between a commander who understands an order and occasionally rejects it for a convincing reason, and a model that routinely invents a military justification for doing something else. The logs contain too much of the latter. The current prompt and evaluation setup do not sufficiently distinguish them.

## References and limitations

- Source reviewed: `commanders/prompts.py`, `commanders/briefing.py`, `commanders/llm.py`, `commanders/campaign.py`, `commanders/config.py`, `commanders/dossier.py`, `commanders/divergence.py`, `engine/orders.py`, and `data/commanders.json`.
- Local context: `config.toml`, `CLAUDE.md`, and `docs/handover-2026-09-30.md`. Historical test and experiment results in the handover were not independently rerun.
- Primary behavioural evidence: the three linked transcripts and the recorded orders in the three runs counted above.
- General reference: [Anthropic's prompting guidance](https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/claude-prompting-best-practices) supports explicit instructions, clear structure, and examples. It is guidance for Claude, not evidence that these changes will work on the current Qwen model.
- No live reproduction, hardware inspection, model comparison, or controlled prompt experiment was performed. The observations are supported by existing records; the proposed causes and fixes remain hypotheses to test.
