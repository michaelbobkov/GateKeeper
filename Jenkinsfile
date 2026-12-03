// GateKeeper per-change pipeline (spec: docs/spec/services/ci.md).
// Triggered by the Gerrit Trigger plugin on every new patchset; the build result is the Verified vote.
// Every check runs in its own catchError block: all stages run and the report is always uploaded,
// but any failed gate makes the build FAILURE -> Verified -1.
// Quality-gate thresholds live in pyproject.toml ([tool.pylint.main] fail-under, [tool.coverage.report] fail_under).

pipeline {
    agent any

    options {
        timeout(time: 30, unit: 'MINUTES')
        timestamps()
        disableConcurrentBuilds()
        buildDiscarder(logRotator(numToKeepStr: '50'))
    }

    environment {
        UV_FROZEN = '1'
        UV_NO_PROGRESS = '1'
        CI = 'true'
    }

    stages {
        stage('Setup') {
            steps {
                sh 'uv sync --frozen'
                sh 'pnpm install --frozen-lockfile'
            }
        }

        stage('Lint') {
            steps {
                catchError(buildResult: 'FAILURE', stageResult: 'FAILURE') {
                    // Pylint first: its json2 output feeds the report even when other linters fail.
                    sh 'uv run pylint gatekeeper api --output-format=json2:pylint.json,colorized'
                }
                catchError(buildResult: 'FAILURE', stageResult: 'FAILURE') {
                    sh 'uv run ruff check . && uv run ruff format --check .'
                }
            }
        }

        stage('Types') {
            steps {
                catchError(buildResult: 'FAILURE', stageResult: 'FAILURE') {
                    sh 'uv run mypy'
                }
            }
        }

        stage('Test') {
            steps {
                catchError(buildResult: 'FAILURE', stageResult: 'FAILURE') {
                    withCredentials([string(credentialsId: 'gatekeeper-test-db-admin-url', variable: 'TEST_DATABASE_ADMIN_URL')]) {
                        sh 'uv run pytest --junitxml=pytest.xml --cov --cov-report=xml:coverage.xml --cov-report=term'
                    }
                }
            }
        }

        stage('Worker') {
            steps {
                catchError(buildResult: 'FAILURE', stageResult: 'FAILURE') {
                    sh 'pnpm --filter @gatekeeper/worker run lint'
                    sh 'pnpm --filter @gatekeeper/worker run typecheck'
                    sh 'pnpm --filter @gatekeeper/worker run test'
                }
            }
        }

        stage('Dashboard') {
            steps {
                catchError(buildResult: 'FAILURE', stageResult: 'FAILURE') {
                    sh 'pnpm --filter @gatekeeper/dashboard run lint'
                    sh 'pnpm --filter @gatekeeper/dashboard run test'
                    sh 'pnpm --filter @gatekeeper/dashboard run build'
                    sh 'pnpm --filter @gatekeeper/dashboard run size'
                }
                catchError(buildResult: 'FAILURE', stageResult: 'FAILURE') {
                    sh 'pnpm run format:check'
                }
            }
        }

        stage('Security') {
            steps {
                catchError(buildResult: 'FAILURE', stageResult: 'FAILURE') {
                    sh 'gitleaks git --redact --no-banner .'
                }
                catchError(buildResult: 'FAILURE', stageResult: 'FAILURE') {
                    sh 'sh scripts/audit-python.sh'  // explicit interpreter: no reliance on the git exec bit (Windows checkouts)
                }
                catchError(buildResult: 'FAILURE', stageResult: 'FAILURE') {
                    sh 'pnpm audit --prod --audit-level high'
                }
            }
        }
    }

    post {
        always {
            junit testResults: 'pytest.xml', allowEmptyResults: true
            archiveArtifacts artifacts: 'pylint.json, pytest.xml, coverage.xml', allowEmptyArchive: true
            script {
                if (!env.GERRIT_CHANGE_ID) {
                    echo 'Not a Gerrit build: report upload skipped.'
                    return
                }
                def externalId = env.BUILD_TAG.replaceAll(/[^A-Za-z0-9._:\/-]/, '-')
                def status = currentBuild.currentResult == 'SUCCESS' ? 'passed' : 'failed'
                def durationS = String.format(Locale.ROOT, '%.1f', currentBuild.duration / 1000.0)
                withEnv(["GK_EXTERNAL_ID=${externalId}", "GK_STATUS=${status}", "GK_DURATION_S=${durationS}"]) {
                    withCredentials([
                        string(credentialsId: 'gatekeeper-hmac-secret', variable: 'REPORT_HMAC_SECRET'),
                        string(credentialsId: 'gatekeeper-url', variable: 'GATEKEEPER_URL'),
                    ]) {
                        // The upload never changes the vote: the dashboard is informational.
                        int rc = sh(returnStatus: true, script: '''
                            uv run gatekeeper upload \
                              --external-id "$GK_EXTERNAL_ID" \
                              --change-id "$GERRIT_CHANGE_ID" \
                              --patchset "$GERRIT_PATCHSET_NUMBER" \
                              --commit-sha "$GERRIT_PATCHSET_REVISION" \
                              --status "$GK_STATUS" \
                              --duration-s "$GK_DURATION_S" \
                              --pylint pylint.json --junit pytest.xml --coverage coverage.xml
                        ''')
                        if (rc != 0) {
                            echo "WARNING: report upload failed (exit ${rc}); the Verified vote is unaffected."
                        }
                    }
                }
            }
        }
    }
}
