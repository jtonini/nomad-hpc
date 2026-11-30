// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 João Tonini
//
// What the scores and figures that students and PIs see mean, said once and
// shown in the (i) beside them on My Activity, Trajectory, Job Explanation
// and Recommendations. Each sentence follows nomad's code (nomad.edu.scoring,
// nomad.edu.insights, nomad.edu.population); change them together.

import { weightWords, weightsOrNull } from './flaggedJobs.js'

export const LEVELS =
  '85 and up is Excellent, 65 Good, 40 Developing, under 40 Needs work.'

// One finished job, one dimension (nomad.edu.scoring).
export const DIM_HELP = {
  cpu:
    'How busy the cores the job asked for were, on average over its run. The score is that ' +
    'share × 1.1, up to 100: 80% busy scores 88, 50% scores 55, 20% scores 22. The CPU time ' +
    'counts every task of the job (Slurm’s TotalCPU), MPI and srun -n jobs included.',
  memory:
    'The job’s peak memory as a share of what it asked for. Best is a peak of 50–90% of the ' +
    'request (70% scores 100); 90–100% scores 80. Under half the request the score is that ' +
    'share × 1.3: 40% scores 52, 20% scores 26, so asking for more than twice the peak is never ' +
    'Good. Running out (OUT_OF_MEMORY) scores 15, and peaking above the request 30. nomad’s ' +
    'advice is the peak × 1.5, rounded up. Memory a job asks for and doesn’t use is closed ' +
    'to other jobs on the node. A job that ran several tasks isn’t scored on memory: Slurm ' +
    'records the largest task’s peak, not the whole job’s.',
  time:
    'How long the job ran as a share of the time limit it asked for. Best is finishing in ' +
    '50–85% of it (about two thirds scores 100); finishing in under 5% scores below 25. ' +
    'Hitting the limit (TIMEOUT) scores 20. A limit far above what the job needs makes it ' +
    'wait longer to start, since Slurm can’t fit it into a gap between other jobs; the limit ' +
    'doesn’t change how fast it runs.',
  io:
    'How much of the job’s reading and writing went to network storage shared by every node ' +
    '(NFS) instead of the node’s own disk. Under 10% on shared storage scores 85 or more; over ' +
    '60%, under 40. A job with almost no I/O scores 80. Scored only where it was measured.',
  gpu:
    'How busy the GPUs the job asked for were, as the GPU monitor (DCGM) measured them: 70% or ' +
    'more scores 95, 40% 70, 15% 45, less than that 15. Jobs without GPUs aren’t scored on it.',
}

// A person over a window (nomad.edu.population.score_person).
// weights: nomad 1.47.0's [edu.weights] (fix 114), as the page's data says them; an
// older nomad sends none and weighed every dimension the same.
export const overallHelp = (days = 90, weights = null) =>
  (weightsOrNull(weights)
    ? `The dimension scores, each averaged over the measured jobs that use it among jobs that ` +
      `finished in the last ${days} days, then averaged counting each by its weight: ` +
      `${weightWords(weights)}. The cores and memory a job holds keep others waiting; a generous ` +
      'time limit mostly makes the job itself start later. '
    : `The average of the dimension scores, each one averaged over the measured jobs that use it, ` +
      `among jobs that finished in the last ${days} days. `) +
  `${LEVELS} The change compares the first ` +
  'and the last week with measured jobs; more than 5 points either way counts as a direction.'

// One job's overall (Job Explanation).
export const jobOverallHelp = (weights = null) =>
  (weightsOrNull(weights)
    ? `This job's dimension scores above, averaged counting each by its weight: ${weightWords(weights)}.`
    : 'The average of this job’s dimension scores above.')

export const measuredHelp = (days = 90) =>
  `Jobs NØMAÐ has a usage record for (from Slurm’s accounting), out of the jobs that finished ` +
  `(completed, failed, ran out of time or out of memory) in the last ${days} days. Only measured jobs are ` +
  'scored. “In all” adds jobs that ended another way, such as cancelled.'

export const sessionsHelp = (days = 7) =>
  `Sessions on lab workstations in the last ${days} days. A session runs from signing in to a ` +
  'workstation until the last program left running there ends, one per workstation. Batch ' +
  'jobs on the clusters are not counted here.'

// Fix 41: a person's RStudio and Jupyter sessions on My Activity.
export const INTERACTIVE_HELP =
  'Your RStudio and Jupyter sessions on the interactive servers. Open: time with at least one ' +
  'session open. Computing: time a notebook kernel or RStudio session used the processor; reading ' +
  'or typing in a notebook, and JupyterLab itself, are open, not computing. Idle: the share of ' +
  'open time spent not computing. ' +
  'Most memory at once: the most your sessions held together. Each notebook kernel is a session ' +
  'of its own.'

// nomad.edu.insights: a dimension becomes an issue when most jobs fall short.
export const ISSUES_HELP =
  'Each cluster and partition is judged on its own: a dimension is listed for one when it ' +
  'scored under 40 (unless the site set another threshold) in at least half of the measured ' +
  'jobs there that use it. Priority: those jobs averaged 15 or less and were 80% or more of ' +
  'them; Needs attention: they averaged 30 or less; otherwise Worth reviewing. A suggested ' +
  'setting comes from the flagged jobs themselves: memory and time from what nearly all of ' +
  'them used (the 95th percentile) with room to spare (×1.5 for memory and for time), rounded ' +
  'to a value Slurm takes; cores and GPUs from what most of them needed. Cores are named by ' +
  'the flag the jobs used: --cpus-per-task for -c, --ntasks for -n, both when the job’s ' +
  'script set it and NØMAÐ can’t tell. Advice on where to ' +
  'run (a workstation or a cluster) comes from workstation sessions in the last 7 days.'

export const weeksHelp = (days = 90) =>
  `Each point is a 7-day stretch, counted from ${days} days ago, with at least one measured ` +
  'job: the average of its jobs’ scores. Overall is the average of the dimensions scored that ' +
  'week. Stretches without measured jobs are skipped.'

export const dimsOverWindowHelp = (days = 90) =>
  `Each dimension averaged over the measured jobs that use it, in the last ${days} days. The ` +
  'number on the right is the change from the first week with jobs to the last; more than 5 ' +
  'either way counts as a direction. “—”: the dimension wasn’t scored in both the first and ' +
  'the last week.'

// app/models/advice.py: what the Console notes when someone opens their own pages.
export const ADVICE_NOTE =
  'NØMAÐ notes which advice it showed you and when, to learn whether the advice helps. ' +
  'The Console shows staff only how many people were shown advice, never who.'
