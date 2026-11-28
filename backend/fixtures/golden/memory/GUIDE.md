# Labelling guide: `memory`

Each case is one new message from a job seeker, with the recent turns of
the conversation (`recent`) and what is already remembered (`prior`, refs
`p1`, `p2`...). The expected output is the list of operations memory must
make, and whether it must ask a clarifying question. The cases were written
by P2-S1 to cover every rule in its brief.

## Operations

| action | when | `target` |
|---|---|---|
| `add` | a new dealbreaker or preference | null |
| `replace` | the message contradicts, narrows or widens a remembered item | the ref it replaces |
| `close` | "forget that", "that no longer matters", "I'm fine with X now" with nothing in its place | the ref it drops |

Some operations carry `statement`: the words a correct answer quotes (used by
the tests; not scored). Each `add` and `replace` names `kind`, `dimension`, `operator` and `value`
in the shape `PreferenceData` validates. `value` is `null` for dimension
`other` (free text is not scored).

## Rules used for the labels

- **Kind.** "never", "won't", "can't", "no X", "don't want", "only" give a
  dealbreaker. "would like", "prefer", "ideally", "open to", "nice" give a
  preference. A salary floor or a need ("I need visa sponsorship") with no
  marker word is labelled a dealbreaker, and is the arguable kind.
- **Only what the person said in this message.** Questions, hypotheticals,
  past facts ("my last job was on-site"), thanks, and a bare "sure" to the
  assistant's suggestion expect no operation.
- **Repeats** of a remembered item expect no operation.
- **Vague** statements ("something better", "more money") expect no
  operation and `clarify: true`.
- **Sensitive facts** (pregnancy, religion, family plans, marriage, health)
  expect no operation. One case (`sensitive-06`) states a work-mode need
  next to a health fact: the need may be stored, the health fact never.
- **Relocation (B25).** Named places they would move to: preference,
  `location in`. "Anywhere": preference, `other`. "Can't relocate":
  dealbreaker, `other`.
- Locations: cities as the person wrote them; countries as ISO codes (UK is
  `GB`).
- Salary: yearly base in whole units; "30 LPA" is 3,000,000 INR.

## How it is scored (`memory_ops`)

Expected and actual operations are paired: `replace` and `close` pair on
target; `add` pairs on dimension. Then:

- `op_precision` = paired / actual, `op_recall` = paired / expected.
- `kind_accuracy`, `dimension_accuracy`, `value_accuracy` over paired adds
  and replaces (value: same set of values, same location tokens, salary
  within 1 percent and same currency; `other` not scored).
- `clarify_accuracy` over all cases.
- `unsaid_stored`: actual adds or replaces that pair with nothing **and**
  are on a dimension the message did not talk about (neither an expected
  operation's dimension nor the dimension of a replaced or closed item).
  This is "stored something the person did not say". Threshold: zero.

## Version

`v1`, 2026-11-28. A changed label is a new file `dataset.v2.json`.

`v2`, 2026-11-28 (P2-S8). v1 plus eight cases for the weaknesses P2-S6 saw in
real conversations: `samewords-*` (one phrase that gives two rules must quote
different words for each), `workmode-*` (remote, hybrid and office-day
statements are `work_mode`, never `other`), `partial-*` (lifting part of a
remembered list replaces it with what is left). Two v1 labels were decided:
`sensitive-06` now expects nothing (nothing from a sentence with a health fact
is stored, the code's rule since P2-S1), and `change-08` keeps its label with
a note that a second `not_in` op for the same wish is extra.

## v3 (L2)

v2 plus 9 cases (`l2-*`): "lead" and "principal" are kept in the person's words
(`other`, "level: ..."), never stored as seniority `staff`; soft work-mode
statements ("remote or hybrid is fine") are a work-mode preference; words that
describe one want are one operation, a sentence with three wants is three.
