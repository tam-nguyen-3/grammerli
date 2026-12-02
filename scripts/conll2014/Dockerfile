ARG BASE_IMAGE=python@sha256:6c1ffdff499e29ea663e6e67c9b6b9a3b401d554d2c9f061f9a45344e3992363
FROM ${BASE_IMAGE}
COPY m2scorer /opt/m2scorer
ENTRYPOINT ["python", "/opt/m2scorer/scripts/m2scorer.py"]
