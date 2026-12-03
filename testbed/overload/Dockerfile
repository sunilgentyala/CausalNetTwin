FROM python:3.12-slim
RUN apt-get update -qq && apt-get install -y -qq iproute2 ethtool procps >/dev/null && pip install -q numpy==2.1.3 pandas==2.2.3 scikit-learn==1.5.2 joblib scipy==1.14.1 matplotlib==3.9.2
WORKDIR /w
