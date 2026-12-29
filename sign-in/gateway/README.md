# Sign-in gateway of PayWise

This is PayWise's own copy of the [sign-in gateway](https://github.com/ani27051982/ai-engineering-portfolio-/tree/main/shared/sign-in-gateway) of the AI engineering portfolio, whose README explains it in full: how a sign-in goes, what happens when something is down, and every setting. The browser gets a cookie that scripts can't read, the tokens stay in Redis, encrypted, and every request goes on with a signed token.

## What is different here

- **A message costs more than a click.** `LIMIT_UPLOAD_COST` says how much one request takes from a person's allowance. With a rate of 1 a second, a burst of 60 and a cost of 6, a person can send 10 messages at once and then one every 6 seconds.
- **Cloud Run instead of Kubernetes.** With `"cloud": "cloud-run"` in [sign-in.json](../sign-in.json), the realm for the cloud expects a secret from the gateway, because Cloud Run has no token that Keycloak accepts as proof. Secret Manager keeps it. The folder `k8s` isn't here.

## Realm files

[sign-in.json](../sign-in.json) describes the role, the test people and the test system. After a change, write the two realms again:

```bash
python3 sign-in/gateway/keycloak/make_realm.py sign-in/sign-in.json
```

## Tests

```bash
cd sign-in/gateway
mvn verify                                             # needs Docker, for Redis and Keycloak
cd keycloak && python3 -m unittest test_make_realm.py
```

Author: Animesh Kumar Dubey
