# Continuous deployment with Bitbucket Pipelines

Every push to `main` runs the tests (`tests/test_lambdas.py`), zips both Lambdas, and updates them in AWS. Bitbucket logs in to AWS with **OIDC**, a temporary login for each run, so no AWS keys are stored in Bitbucket.

### 1. Put the code in a Bitbucket repo
Bitbucket → **Create → Repository** → name `weather-ingestion` (no README, no .gitignore), then push this project to it:
```
git remote add bitbucket https://bitbucket.org/<WORKSPACE>/weather-ingestion.git
git push -u bitbucket main
```

### 2. Turn on Pipelines and copy the OIDC details
Repository settings → **Pipelines → Settings** → enable Pipelines.
Repository settings → **Pipelines → OpenID Connect** → copy the **Identity provider URL** and the **Audience**.

### 3. AWS: add Bitbucket as an identity provider (once)
IAM → **Identity providers → Add provider** → OpenID Connect → paste the Provider URL and Audience → **Add provider**.

### 4. AWS: create the deploy role
IAM → **Roles → Create role** → **Web identity** → choose the Bitbucket provider and audience → Next → skip the policy list → name `bitbucket-deploy-role` → **Create role**.
Open the role → **Add permissions → Create inline policy → JSON** → paste `policies/bitbucket_deploy_policy.json` → name `deploy-weather-lambdas` → Create.
Copy the role **ARN** (`arn:aws:iam::<ACCOUNT_ID>:role/bitbucket-deploy-role`).

### 5. Bitbucket: add the role as a variable
Repository settings → **Pipelines → Repository variables** → Name `AWS_ROLE_ARN`, Value = the role ARN → **Add**.

### 6. Run it
Pipelines → **Run pipeline** (branch `main`), or push any change. Both steps should go green. In AWS Lambda, *Last modified* on both functions updates to the time of the run.

**Demo:** change a `print(...)` message in `weather_ingest`, push, wait for the pipeline, then run the Lambda's Test: the new message shows in the log.
