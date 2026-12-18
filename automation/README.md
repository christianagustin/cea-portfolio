# Site robot

An automation that keeps the portfolio alive. It runs four times a day in GitHub Actions.

1. Reads recent remote job posts from Jobicy, Himalayas, Remotive and Remote OK
2. Counts what companies ask for, with the same rules as Job Match on the site
3. Retypes half of the portrait out of those job titles and skills
4. Checks every link on the site, opens an issue if one breaks and closes it once fixed
5. Publishes the result to the `live` branch, where the page reads it

If one job board is down, the run carries on with the others. If too few posts come back, it keeps the last good result. It uses plain rules, not an AI model, because counting words doesn't need one.
