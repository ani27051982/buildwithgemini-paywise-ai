# PayWise on Google Cloud, with sign-in

This module makes everything in front of the agent: the gateway, Keycloak and the page's server on Cloud Run, one load balancer for two names, Redis for sessions, a small PostgreSQL for the accounts, Firestore for invoices, and a private bucket for receipts.

![Deployment on Google Cloud: load balancer, Cloud Run services, the agent on Agent Runtime, data and platform. The color key is in the picture](../../../docs/deployment.png)

Nobody has run it on a real Google Cloud project yet. `terraform test` checks its plan, and the realm file and the invitation were tried with the same Keycloak image, a PostgreSQL and these settings on one computer.

## What it costs

Redis and the database cost about $90 a month together, also when nobody uses PayWise. The gateway and Keycloak, which always run one copy, the load balancer and Gemini come on top. `terraform destroy` stops all of it, after `deletion_protection = false` and one more `terraform apply`.

## Steps

You need a Google Cloud project with billing, two names of a domain of yours, [Terraform](https://developer.hashicorp.com/terraform/install), Docker, `gcloud`, and `agents-cli`.

1. Make the agent's place and its identity, from the root of the repository. Note the outputs `agent_runtime_resource_name` and `app_service_account_email`.

   ```bash
   agents-cli infra single-project
   ```

2. Fill in your values, and make the image repository first.

   ```bash
   cd deployment/terraform/sign-in
   cp terraform.tfvars.example terraform.tfvars
   terraform init
   terraform apply -target=google_artifact_registry_repository.images
   ```

3. Build and push the three images, from the root of the repository.

   ```bash
   IMAGES=$(terraform -chdir=deployment/terraform/sign-in output -raw image_repository)
   gcloud auth configure-docker "${IMAGES%%/*}"
   docker build --platform linux/amd64 -t "$IMAGES/gateway:v1" sign-in/gateway
   docker build --platform linux/amd64 -t "$IMAGES/keycloak:v1" sign-in/gateway/keycloak
   docker build --platform linux/amd64 -t "$IMAGES/page:v1" -f frontend/Dockerfile .
   for name in gateway keycloak page; do docker push "$IMAGES/$name:v1"; done
   ```

4. Make the rest, and point an A record of both names at the output `address`. Google makes the certificate once they lead there, which can take an hour.

   ```bash
   terraform -chdir=deployment/terraform/sign-in apply
   ```

5. Deploy the agent with the settings of the sign-in. Without them it doesn't start in the cloud.

   ```bash
   agents-cli deploy --service-account <app_service_account_email> \
     --update-env-vars "$(terraform -chdir=deployment/terraform/sign-in output -raw agent_settings)"
   ```

   For places and addresses it also needs `GOOGLE_MAPS_API_KEY`. Keep the key in Secret Manager and add `--secrets`.

6. Invite the first person.

   ```bash
   gcloud run jobs execute paywise-invite --region=<region> --wait \
     --args=<user name>,<mail>,<first name>,<last name>
   ```

   The job's log shows the ID of the account, and a password for the first sign-in, when they choose their own. Whoever may read the project's logs sees it too, so pass it on soon.

Already have a default Firestore database in the project? Then take it over before step 4: `terraform import google_firestore_database.invoices "(default)"`.

**Try first:** send one message. It shows whether Agent Runtime hands the person's token on to the agent unchanged, which is the one step that couldn't be tried without a cloud account. If it doesn't, every message is answered with "The assistant can't be reached right now", and nobody sees anything of anybody else.

## Good to know

- **The state holds secrets.** Keep it in a private bucket, not in the repository: add a `backend "gcs"` block to `versions.tf`.
- **Keycloak has one copy.** Copies would have to talk to each other, which Cloud Run doesn't allow. While it restarts, people who are signed in go on for up to 5 minutes, and new sign-ins wait.
- **Its admin pages have no public address.** Accounts come from the job. For anything else, such as switching an account off, start a machine in the network and use Keycloak's `kcadm.sh` there.
- **The realm file is read once,** when Keycloak starts with an empty database.

## Checks

```bash
terraform init -backend=false && terraform validate && terraform test
```

Author: Animesh Kumar Dubey
