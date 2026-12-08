# Retrieval evaluation

_Run 2026-12-08 - top-k = 6, similarity threshold = 0.6_

**Correct source retrieved: 20/20** (hybrid (vector + keyword), the app's default)

| Metric | Vector only | Hybrid (vector + keyword) |
|---|---|---|
| Correct document in top-6 (or correctly nothing, for out-of-scope) | 19/20 | 20/20 |
| Correct document **and** page/section | 19/20 | 20/20 |
| Correct document ranked #1 (in-scope questions) | 17/18 | 18/18 |
| Mean reciprocal rank (in-scope) | 0.944 | 1.0 |
| Out-of-scope questions correctly refused | 2/2 | 2/2 |

Per-question results for hybrid (vector + keyword); the rank column also shows vector only.

| # | Question | Expected source | Top hit (similarity) | Rank | Doc | Page/section |
|---|---|---|---|---|---|---|
| 1 | What are the six Functions in the CSF 2.0 Core? | NIST.CSWP.29_Cybersecurity_Framework_2.0.pdf | NIST.CSWP.29_Cybersecurity_Framework_2.0.pdf (pp. 19-20) (0.79) | 1 (vector: 1) | ✅ | ✅ |
| 2 | What do the CSF Tiers describe, and what are the four Tiers called? | NIST.CSWP.29_Cybersecurity_Framework_2.0.pdf | NIST.CSWP.29_Cybersecurity_Framework_2.0.pdf (pp. 31-32) (0.71) | 1 (vector: 1) | ✅ | ✅ |
| 3 | What's the difference between a Current Profile and a Target Profile? | NIST.CSWP.29_Cybersecurity_Framework_2.0.pdf | NIST.CSWP.29_Cybersecurity_Framework_2.0.pdf (p. 11) (0.70) | 1 (vector: 1) | ✅ | ✅ |
| 4 | Should we let staff browse social media sites on work computers? | NIST.IR.7621r1_Small_Business_Information_Security.pdf | NIST.IR.7621r1_Small_Business_Information_Security.pdf (pp. 27-28) (0.62) | 1 (vector: 1) | ✅ | ✅ |
| 5 | How should we get rid of old company computers and hard drives safely? | NIST.IR.7621r1_Small_Business_Information_Security.pdf | NIST.IR.7621r1_Small_Business_Information_Security.pdf (p. 28) (0.75) | 1 (vector: 1) | ✅ | ✅ |
| 6 | Our office keeps losing power during storms. What equipment protects our computers and data? | NIST.IR.7621r1_Small_Business_Information_Security.pdf | NIST.IR.7621r1_Small_Business_Information_Security.pdf (p. 25) (0.72) | 1 (vector: 1) | ✅ | ✅ |
| 7 | How should I set up the office Wi-Fi router securely? | NIST.IR.7621r1_Small_Business_Information_Security.pdf | NIST.IR.7621r1_Small_Business_Information_Security.pdf (p. 27) (0.71) | 1 (vector: 1) | ✅ | ✅ |
| 8 | If I use full-disk encryption, where should I keep a copy of the encryption key? | NIST.IR.7621r1_Small_Business_Information_Security.pdf | NIST.IR.7621r1_Small_Business_Information_Security.pdf (p. 28) (0.72) | 1 (vector: 1) | ✅ | ✅ |
| 9 | What does a recovery playbook typically include? | NIST.SP.1300_CSF_Small_Business_Quick_Start.pdf | NIST.SP.1300_CSF_Small_Business_Quick_Start.pdf (p. 8) (0.75) | 1 (vector: 1) | ✅ | ✅ |
| 10 | What questions should a small business ask itself about its incident response plan? | NIST.SP.1300_CSF_Small_Business_Quick_Start.pdf | NIST.SP.1300_CSF_Small_Business_Quick_Start.pdf (p. 7) (0.76) | 1 (vector: 1) | ✅ | ✅ |
| 11 | Which password hashing algorithm should I use, and with what parameters? | OWASP_Password_Storage_Cheat_Sheet.md | OWASP_Password_Storage_Cheat_Sheet.md (Password Hashing Algorithms) (0.80) | 1 (vector: 1) | ✅ | ✅ |
| 12 | What is a pepper, and how is it different from a salt? | OWASP_Password_Storage_Cheat_Sheet.md | OWASP_Password_Storage_Cheat_Sheet.md (Methods for Enhancing Password Storage > Peppering > Common requirements for peppering strategies) (0.67) | 1 (vector: 1) | ✅ | ✅ |
| 13 | Is there a maximum input length I need to worry about with bcrypt? | OWASP_Password_Storage_Cheat_Sheet.md | OWASP_Password_Storage_Cheat_Sheet.md (Password Hashing Algorithms > bcrypt > Input Limits of bcrypt) (0.87) | 1 (vector: 1) | ✅ | ✅ |
| 14 | What minimum password length should an application enforce? | OWASP_Authentication_Cheat_Sheet.md | OWASP_Authentication_Cheat_Sheet.md (Authentication General Guidelines > Implement Proper Password Strength Controls) (0.77) | 1 (vector: 1) | ✅ | ✅ |
| 15 | What should the error message say when a user types the wrong password? | OWASP_Authentication_Cheat_Sheet.md | OWASP_Authentication_Cheat_Sheet.md (Authentication General Guidelines > Authentication and Error Messages > Authentication Responses) (0.78) | 1 (vector: 1) | ✅ | ✅ |
| 16 | A user lost the phone they use for MFA. How should we let them back in? | OWASP_Multifactor_Authentication_Cheat_Sheet.md | OWASP_Multifactor_Authentication_Cheat_Sheet.md (Implementing MFA > Resetting MFA) (0.76) | 1 (vector: 1) | ✅ | ✅ |
| 17 | Attackers keep spamming our users with login approval prompts until someone taps accept. What can we do? | OWASP_Multifactor_Authentication_Cheat_Sheet.md | OWASP_Multifactor_Authentication_Cheat_Sheet.md (MFA Attack Patterns and Mitigations > MFA Fatigue (Push Notification Bombing)) (0.66) | 1 (vector: -) | ✅ | ✅ |
| 18 | What kinds of data should never be written to application logs? | OWASP_Logging_Cheat_Sheet.md | OWASP_Logging_Cheat_Sheet.md (Design, implementation, and testing > Data to exclude) (0.78) | 1 (vector: 1) | ✅ | ✅ |
| 19 | What is the capital of France? | (none - out of scope) | NIST.CSWP.29_Cybersecurity_Framework_2.0.pdf (p. 8) (0.41) | - (vector: -) | ✅ | ✅ |
| 20 | How do I configure horizontal pod autoscaling in Kubernetes? | (none - out of scope) | OWASP_Password_Storage_Cheat_Sheet.md (Password Hashing Algorithms > Argon2id) (0.55) | - (vector: -) | ✅ | ✅ |
