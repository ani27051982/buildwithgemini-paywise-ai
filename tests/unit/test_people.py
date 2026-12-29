"""Who is asking: whose tokens are taken, what happens while Keycloak is away, and that
nothing runs open by mistake.

Author: Animesh Kumar Dubey
"""

import asyncio
import time

import jwt
import pytest

import people
from people import (
    LOCAL,
    KeycloakAway,
    NotAMember,
    SignIn,
    SignInFirst,
    SigningKeys,
    from_this_computer,
    load_rules,
    member,
    rules_from,
    token_check,
)


def who(realm, token, keys=None):
    return asyncio.run(token_check(realm.sign_in, keys)(token))


def test_a_good_token_names_the_person_and_only_roles_that_paywise_knows(realm):
    ada = who(realm, realm.person("ada-1", "member", "second-step"))

    assert (ada.id, ada.name, ada.roles) == ("ada-1", "ada-1 Test", {"member"})
    robot = who(realm, realm.token(sub="r1", preferred_username="service-account-demo-robot"))
    assert (robot.name, robot.roles) == ("service-account-demo-robot", frozenset())
    assert who(realm, realm.token(sub="x", roles="member")).name == "Unnamed"


@pytest.mark.parametrize(
    "claims",
    [
        {"exp": int(time.time()) - 60},
        {"aud": "order-saga-api"},
        {"iss": "http://localhost/realms/other"},
        {"exp": None},
        {"sub": None},
        {"sub": "ada/invoices"},
        {"sub": ".."},
        {"sub": ""},
    ],
)
def test_other_tokens_are_refused(realm, claims):
    with pytest.raises(SignInFirst):
        who(realm, realm.token(roles=["member"], **claims))


def test_a_token_that_is_not_ours_is_refused(realm):
    for token in ("", "not-a-token"):
        with pytest.raises(SignInFirst):
            who(realm, token)
    # Signed with a key of somebody else, under a name that Keycloak doesn't know.
    stranger = jwt.encode({"sub": "ada"}, "x" * 32, algorithm="HS256", headers={"kid": "other"})
    with pytest.raises(SignInFirst, match="no key"):
        who(realm, stranger)
    # The same under the name of the real key: a shared secret is no signature here.
    forged = jwt.encode({"sub": "ada"}, "x" * 32, algorithm="HS256", headers={"kid": "first"})
    with pytest.raises(SignInFirst):
        who(realm, forged)


def test_keys_are_kept_and_asked_for_again_when_a_new_one_appears(realm):
    clock = [0.0]
    keys = SigningKeys(realm.sign_in.jwks_uri, now=lambda: clock[0])
    old = realm.person("ada", "member")
    for _ in range(3):
        who(realm, old, keys)
    assert realm.asked == 1

    realm.change_key("second")
    new = realm.person("ada", "member")
    with pytest.raises(SignInFirst):  # asked a moment ago, so not again yet
        who(realm, new, keys)
    clock[0] = 11
    assert who(realm, new, keys).id == "ada"
    assert realm.asked == 2

    realm.away = True
    clock[0] = 700  # the keys are old, but Keycloak is away: they go on working
    assert who(realm, new, keys).id == "ada"


def test_without_any_key_keycloak_is_said_to_be_away(realm):
    realm.away = True
    with pytest.raises(KeycloakAway):
        who(realm, realm.person("ada", "member"))


def test_only_members_get_in_and_everybody_is_local_without_sign_in(realm):
    check = token_check(realm.sign_in)

    assert asyncio.run(member(check, realm.person("ada", "member"))).id == "ada"
    with pytest.raises(NotAMember):
        asyncio.run(member(check, realm.person("nora")))
    assert asyncio.run(member(None, "")) is LOCAL


# --- settings ------------------------------------------------------------------------


def test_sign_in_settings(monkeypatch):
    assert SignIn.from_env() is None

    monkeypatch.setenv("OIDC_ISSUER_URI", "https://id.example/realms/paywise")
    with pytest.raises(ValueError, match="both"):
        SignIn.from_env()
    monkeypatch.setenv("OIDC_AUDIENCE", "paywise-api")
    settings = SignIn.from_env()
    assert settings.jwks_uri == (
        "https://id.example/realms/paywise/protocol/openid-connect/certs"
    )
    monkeypatch.setenv("OIDC_JWKS_URI", "http://keycloak:8080/certs")
    assert SignIn.from_env().jwks_uri == "http://keycloak:8080/certs"
    monkeypatch.setenv("OIDC_ISSUER_URI", "http://id.example/realms/paywise")
    with pytest.raises(ValueError, match="https"):
        SignIn.from_env()
    monkeypatch.setenv("OIDC_ISSUER_URI", "id.example")
    with pytest.raises(ValueError, match="http or https"):
        SignIn.from_env()


@pytest.mark.parametrize("cloud", ["GOOGLE_CLOUD_AGENT_ENGINE_ID", "K_SERVICE"])
def test_nothing_starts_in_the_cloud_without_sign_in(monkeypatch, cloud):
    monkeypatch.setenv(cloud, "something")
    with pytest.raises(ValueError, match="starts only with sign-in"):
        SignIn.from_env()


def test_this_computer():
    assert from_this_computer("127.0.0.1") and from_this_computer("::1")
    assert from_this_computer(None) and from_this_computer("testclient")
    assert not from_this_computer("192.168.1.20")


# --- the table -----------------------------------------------------------------------


def test_the_table_says_for_each_route_who_may_use_it():
    page, agent = load_rules("page"), load_rules("agent")

    assert page["POST /chat"].roles == {"member"} and not page["POST /chat"].open
    assert page["GET /healthz"].open
    assert agent["POST /a2a/app"].roles == {people.MEMBER}


@pytest.mark.parametrize("allow", ["everyone", ["membr"], [], None])
def test_a_broken_table_stops_the_start(allow):
    table = {"roles": {"member": ""}, "page": [{"route": "GET /x", "allow": allow}]}
    with pytest.raises(ValueError, match=r"permissions\.json"):
        rules_from(table, "page")
