# Answer-quality evaluation

_Run 2026-12-08 - 20 questions through the full pipeline; answers graded by `claude-opus-5-5` against the passages the answering model saw_

**Faithfulness: 141/143 (99%) of claims supported by the retrieved passages**

| Metric | Result |
|---|---|
| Claims supported by the retrieved passages (faithfulness) | 141/143 (99%) |
| Cited claims supported by the passage they cite (citation accuracy) | 136/137 (99%) |
| Claims with no citation | 6 |
| In-scope questions answered fully / partially / not at all | 18 / 0 / 0 (of 18) |
| Out-of-scope questions correctly declined | 2/2 |
| Cost of this run: answers + judging | $0.44 + $0.46 |

| # | Question | Status | Claims supported | Cited claims supported | Answers question | Judge notes |
|---|---|---|---|---|---|---|
| 1 | What are the six Functions in the CSF 2.0 Core? | answered | 11/11 | 10/10 | fully | The claim that each Function has a two-letter identifier and Categories is uncited, though Source 3 supports it. Saying the order has 'no significance' slightly overstates the sources, since Source 1 says the order is intended to resonate with those operationalizing risk management. |
| 2 | What do the CSF Tiers describe, and what are the four Tiers called? | answered | 6/6 | 6/6 | fully |  |
| 3 | What's the difference between a Current Profile and a Target Profile? | answered | 10/10 | 9/9 | fully | The opening summary sentence is uncited but is a reasonable paraphrase of the definitions in source 1. |
| 4 | Should we let staff browse social media sites on work computers? | answered | 6/6 | 5/5 | fully |  |
| 5 | How should we get rid of old company computers and hard drives safely? | answered | 8/8 | 8/8 | fully |  |
| 6 | Our office keeps losing power during storms. What equipment protects our computers and data? | answered | 9/9 | 9/9 | fully |  |
| 7 | How should I set up the office Wi-Fi router securely? | answered | 9/9 | 9/9 | fully |  |
| 8 | If I use full-disk encryption, where should I keep a copy of the encryption key? | answered | 4/4 | 3/3 | fully | The opening summary sentence carries no citation, but sources 1, 3 and 6 support it. |
| 9 | What does a recovery playbook typically include? | answered | 3/3 | 3/3 | fully |  |
| 10 | What questions should a small business ask itself about its incident response plan? | answered | 8/8 | 8/8 | fully |  |
| 11 | Which password hashing algorithm should I use, and with what parameters? | answered | 9/9 | 9/9 | fully |  |
| 12 | What is a pepper, and how is it different from a salt? | answered | 12/12 | 11/11 | fully | The claim that salting hides whether two users share a password carries no citation, though source 2 supports it. |
| 13 | Is there a maximum input length I need to worry about with bcrypt? | answered | 7/8 | 7/7 | fully | The remark that a 64-character maximum 'fits within bcrypt's limit' is the answer's own inference and is not in any source. It also glosses over the difference between characters and bytes: multibyte Unicode characters can exceed 72 bytes. |
| 14 | What minimum password length should an application enforce? | answered | 6/6 | 6/6 | fully |  |
| 15 | What should the error message say when a user types the wrong password? | answered | 7/7 | 7/7 | fully |  |
| 16 | A user lost the phone they use for MFA. How should we let them back in? | answered | 11/12 | 11/12 | fully | The claim that a lost phone raises SIM-swap risk is not in source 5, which only describes SIM swaps as attackers convincing a carrier to transfer a number; it does not link them to lost phones. |
| 17 | Attackers keep spamming our users with login approval prompts until someone taps accept. What can we do? | answered | 6/6 | 6/6 | fully |  |
| 18 | What kinds of data should never be written to application logs? | answered | 9/9 | 9/9 | fully |  |
| 19 | What is the capital of France? | not_found | - | - | declined ✅ |  |
| 20 | How do I configure horizontal pod autoscaling in Kubernetes? | not_found | - | - | declined ✅ |  |

## Unsupported claims

- **#13**: A 64-character minimum for the maximum length fits within bcrypt's limit.
- **#16**: A lost phone raises SIM-swap risk if SMS was a factor.
