# SIH26167 source review — 2026-11-17

The institutional SIH problem page returns HTTP 403. A mentor-published copy is accessible at https://github.com/aminurhossain/SatQuery-AI/blob/3ee77f9601990a27d6f88ff3be2ed3628cb3f60d/README.md. Its listed SAC name/email match the official SAC SIH2022 contact directory (https://vedas.sac.gov.in/vcms/en/sih2022.html). This corroborates affiliation; it does not independently authenticate ownership of the GitHub account or the final institutional brief.

The published scope includes single-image questions, an additional image task, temporal change, optical–SAR analysis and agent orchestration. Its VQA criterion names both VRSBench and RSVQA. Existing evidence covers RSVQA and VRSBench captions but not VRSBench VQA: that was a missing public evaluation, not an external-access blocker. It is now implemented/evaluated separately: 54.02% local exact match on 37,409 questions, not semantic-judge equivalence.

The described private Cartosat-2S/RISAT evaluation keeps reference annotations hidden from teams. Request the authorized input/submission procedure and organizer-run results, not disclosure of hidden labels. Do not tune on withheld annotations. No official benchmark pass thresholds are stated in this copy; local engineering gates are not official SIH qualification.

Cloud judging is an author protocol option; this copy does not explicitly mandate a particular cloud service. Resolve the organizer's scoring protocol before treating credentials as a mandatory completion requirement.

## Latest access recheck

The institutional problem page was rechecked and returned HTTP 403. Public search found reproduced briefs but no authorized private evaluation download/submission instructions. A task-specific filename search in Downloads and the project found no Cartosat/RISAT package. The existing frozen public-input bundle passes its manifest hash checks; no labels were opened, predictions changed or private scores generated. Organizer-issued portal/package/specifications have been requested from the user. Check 20 remains unverified; no additional test reruns or speculative sensor conversions are warranted until those inputs arrive.
