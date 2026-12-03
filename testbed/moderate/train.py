import joblib, policy
rand = policy.load("rand"); obs = policy.load("obs")
twin = policy.Twin().fit(rand); corr = policy.Twin().fit(obs)
joblib.dump((twin, corr), "data/models.joblib")
print(len(rand), len(obs), {a: sum(x["action"] == a for x in obs) for a in policy.ACTIONS})
