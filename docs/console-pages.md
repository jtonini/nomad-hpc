# Console page rules

How the Console's pages are laid out, so that a page reads calmly and the
same rules hold on every page and in every view (a student's, a PI's,
staff's). A new page, or a page that changes, follows them.

## Start from one place

- A page opens with one summary: its main figure or state, and one
  sentence on what follows. How I'm doing, for one: the score, the jobs it
  rests on, its direction, and "One change would help most: below".
- What to do comes before the figures behind it: on How I'm doing, what to
  change comes before the scores.

## Details on asking

- The figures behind a piece of advice (the jobs it came from, how a number
  was worked out) open on a click: a count that opens the jobs, a row that
  opens under itself.
- At most one ⓘ per heading or figure, for what a word means.
- On a page of findings, the quieter ones (notices, info) open on a click
  under the critical and warning ones.
- A log keeps each entry to one line: what, on what, its details in words
  ("method: demo"), who and when.

## A long list goes in a box

- A list that can be long (jobs, a lab's members, folders, clean-up lines)
  goes in `ScrollBox` (`components/common/ScrollBox.jsx`): about 12 rows
  tall, it scrolls inside, a table's column names stay at its top, and a
  line under it says when there is more below.
- The line above the list says how many there are and in which order
  ("the 50 that ended last, newest first").
- With a row opened to its details, the box opens to its full length
  (`open`), and closing the row keeps it where it was on the screen.
- Not on a phone (under 640 px): there a box that scrolls inside the page is
  hard to scroll past, so the list is as long as it is.
- A list someone must go through to the end (the term check) stays out of
  a box.

## Repeats become one line

- A figure shown in a page's summary is not shown again in a tile of its
  own lower down: a section gives its figures as one line of words
  ("People 16 · Shannon H′ 2.223 ⓘ · Simpson D 0.882 ⓘ").
- A card with nothing to show is left out, and so is a chart with nothing
  to draw: the sentence above it says so.

- Rows that repeat, such as runs of one job that ended the same way one
  after another, are one line that says how many ("3 runs"); the others
  show under it on a click (`groupEnded` in `lib/jobs.js`).

## Width

- Pages stop widening at 1280 px (`AppLayout`); the corridor, the shell and
  the node timeline take the whole width.
- Running text: up to about 75 characters a line (`max-w-prose`).

## Text sizes

| Size | For | Class |
|---|---|---|
| 12 px | notes under a figure, small labels; nothing smaller | `text-[12px]` |
| 13 px | second lines, table cells | `text-xs` (set in `tailwind.config.js`) |
| 14 px | text | `text-sm` |
| 16–18 px | section headings, in sentence case | `text-base` / `text-lg font-semibold` |
| 24 px and up | the page's title, its main figure | `text-2xl` and up |

Small capitals stay only for the labels of figure tiles (the Overview's).

## Colour

- Red and amber for what needs doing or went wrong, not for decoration.
- A card that needs attention keeps the page's plain background and shows
  its colour on its left edge, its icon and its word: a page of cards
  tinted all over reads as one alarm.
- A state is never told by colour alone: a word goes with it.
- The usual state is quiet: a workstation "online" is a small dot and the
  word; only what needs a look ("offline", "degraded") is a badge. A count
  turns amber only past a mark that matters (one failed job in five), not
  on every row.
- Money, a score or a forecast is plain text: amber and red are for what
  needs doing.
- A chart's legend names job states in plain words ("Out of memory", not
  `OUT_OF_MEMORY`): `endWord` and `STATE_COLORS` in `lib/jobs.js` give the
  words and the colours, the same on every chart.
- In light mode, the pale warning and link colours made for the dark
  background take darker shades (`index.css`), 5:1 contrast or more. A new
  colour gives both shades (`text-amber-700 dark:text-amber-300`).

## Boxes people type in

- A box for a path or for a name the Console knows finishes it with **Tab**,
  as a shell does (`components/TabComplete.jsx`, `lib/complete.js`): one
  that fits is finished; several go as far as they share and are shown to
  pick from; none says so. A path's folders are read as the person, through
  the machine's gate; a name comes from what the page has (the people, the
  labs, the nodes, the partitions, the log shown).
- Where it is: a path in My files, Copy to... and Submit's folder; the
  header search (the highlighted result's name); Ask for an account (the
  lab or its PI); the Find boxes of People, the audit log, the unused data
  and the account requests; a condo's owners (the last name in the list);
  Submit's partition; the admin actions' node, person, lab and site.
- Tab finishes only with something typed and the caret at its end; else,
  and with Shift, it moves on as usual. Notes, messages, passwords and the
  script editor keep Tab as it is.

## Checking a page

- Light and dark, a wide screen and a phone 390 px wide: nothing scrolls
  sideways.
- The page's helpers have tests: `node --test src/lib/*.test.mjs` in
  `console/frontend`.
