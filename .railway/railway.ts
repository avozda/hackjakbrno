// Railway project: api (FastAPI) + iris (IRIS for Health). The tag model runs on Modal
// (deploy/modal/tag_model.py). See docs/deploy.md.
//
//   railway config plan / railway config apply      # this file -> Railway settings
// Pushes to main redeploy automatically (GitHub source); watch patterns keep each service
// from rebuilding on unrelated changes. Manual deploys still work:
//   railway up deploy/iris --path-as-root --service iris
//   railway up --service api                         # from the repo root
import { defineRailway, github, preserve, project, service, volume } from "railway/iac";

const REGION = "europe-west4"; // EU: tray photos are health data
const REPO = "avozda/hackjakbrno";

export default defineRailway(() => {
  // IRIS keeps its whole data directory (durable %SYS: config, FHIR repo, Kitchen.*) here.
  // A fresh install with the FHIR endpoint is ~2 GB; the Hobby plan's default volume is 5 GB.
  const irisData = volume("iris-data", {
    region: "europe-west4-drams3a", // the zone Railway placed it in; changing it would move the data
    sizeMB: 5000,
    alerts: { usage: { "80": {}, "95": {}, "100": {} } },
  });

  // No public domain: only the api reaches it, over the private network
  // (iris.railway.internal:1972 superserver, :52773 FHIR REST).
  const iris = service("iris", {
    source: github(REPO, { branch: "main", rootDirectory: "deploy/iris", checkSuites: true }),
    build: { builder: "DOCKERFILE", dockerfilePath: "Dockerfile", watchPatterns: ["deploy/iris/**"] },
    replicas: { [REGION]: 1 },
    deploy: { restartPolicyType: "ON_FAILURE", restartPolicyMaxRetries: 5 },
    volumeMounts: { "/durable": irisData },
    env: {
      IRIS_PASSWORD: preserve(), // build arg: replaces the default SYS password
    },
  });

  const api = service("api", {
    // checkSuites: wait for GitHub checks on the commit to pass before deploying ("Wait for CI").
    source: github(REPO, { branch: "main", checkSuites: true }),
    build: {
      builder: "DOCKERFILE",
      dockerfilePath: "Dockerfile", // repo root
      watchPatterns: ["Dockerfile", "requirements-services.txt", "app/**", "hack-jak-brno-kolik-toho-pacient-snedl/*.csv"],
    },
    replicas: { [REGION]: 1 },
    // Creates the FHIR endpoint + Kitchen.* tables on a fresh IRIS; no-op afterwards.
    preDeploy: "python -m app.scripts.bootstrap_iris",
    healthcheck: "/health",
    healthcheckTimeout: 120,
    deploy: { restartPolicyType: "ON_FAILURE", restartPolicyMaxRetries: 5, preDeployTimeoutSeconds: 900 },
    env: {
      IRIS_HOST: iris.env.RAILWAY_PRIVATE_DOMAIN,
      IRIS_PORT: "1972",
      IRIS_PASSWORD: iris.env.IRIS_PASSWORD,
      FHIR_BASE_URL: "http://iris.railway.internal:52773/fhir/r4/",
      // Tag reader uses the same Gemini endpoint as leftovers (TAG_MODEL_URL empty -> GeminiTagBackend).
      // To switch back to self-hosted vLLM on Modal (deploy/modal/tag_model.py), set TAG_MODEL_URL,
      // TAG_MODEL="Qwen/Qwen3-VL-2B-Instruct", and TAG_MODEL_API_KEY.
      TAG_MODEL_URL: "",
      TAG_MODEL: "gemini-4-hydrogen",
      CHAT_MODEL: "gemini-4-hydrogen",
      LEFTOVER_MODEL: "gemini-4-hydrogen", // before/after leftover estimation
      LEFTOVER_SAMPLES: "3", // 3 parallel samples: median smooths variance + flags uncertain items via spread
      LEFTOVER_THINKING: "low", // p90 16 s -> 7 s on the 21-pair eval (3 samples), no accuracy loss seen
      // Secrets: never in this file. Set once with `railway variables --service api --set KEY=...`.
      TAG_MODEL_API_KEY: preserve(), // optional: only used when TAG_MODEL_URL points at Modal vLLM
      GOOGLE_API_KEY: preserve(),
    },
  });

  // Live demo: the Expo app built for web (react-native-web), served by Caddy. Railway builds it
  // from mobile/ (mobile/Dockerfile.web: `expo export --platform web`, then a static SPA).
  const web = service("web", {
    source: github(REPO, { branch: "main", rootDirectory: "mobile", checkSuites: true }),
    // "**": a narrower pattern (mobile/**) made Railway skip `railway up` builds of this service.
    build: { builder: "DOCKERFILE", dockerfilePath: "Dockerfile.web", watchPatterns: ["**"] },
    replicas: { [REGION]: 1 },
    deploy: { restartPolicyType: "ON_FAILURE", restartPolicyMaxRetries: 5 },
    env: {
      EXPO_PUBLIC_API_URL: "https://api-production-7a0605e8.up.railway.app", // inlined into the bundle at build time
    },
  });

  return project("hackjakbrno", {
    variables: { managed: true },
    resources: [iris, api, web, irisData],
  });
});
