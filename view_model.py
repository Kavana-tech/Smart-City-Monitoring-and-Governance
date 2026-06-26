import joblib

model = joblib.load("air_quality_model.pkl")

print("Model Type:", type(model))
print(model)
print(type(model))