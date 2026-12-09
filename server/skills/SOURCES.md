# Skills used on every suggested reply

Copied unchanged. `server/reply_skills.py` loads them.

| Skill | From | Version (commit) | License |
|---|---|---|---|
| humanizer | github.com/blader/humanizer | a32f24407364c74c812b43c15926d638bee1e072 | MIT (see humanizer/LICENSE) |
| airbnb-host | github.com/FerroxLabs/murage, skills-library/airbnb-host | 40231244042cc2f9bfee4b1ad9bc5d53fca4e1dd | Apache-2.0 (stated in SKILL.md) |

Restart Savannah after changing a skill file: `systemctl --user restart savannah`

# Skills used by Conviction's news analyst

Copied unchanged from github.com/anthropics/financial-services (Apache-2.0), commit 18162e3e891fc005e5e44523e392e73a1a202da8,
plugins/vertical-plugins/equity-research/skills/. `server/conviction_news.py` uses only the sections named there.

| Skill | Used for |
|---|---|
| earnings-analysis | what makes a results release matter (beat/miss, guidance, new information only) |
| catalyst-calendar | the kinds of events that move a business, and high / moderate / routine impact |
