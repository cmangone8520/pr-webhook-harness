Feature: Review handlers degrade gracefully
  A failed GitHub lookup or Semgrep run narrows what a reviewer knows, but it still posts.

  Scenario: Hygiene review still posts when the PR's commits can't be listed
    Given the hygiene review handler
    And the PR diff changes "app/payments.py"
    And GitHub fails to list the PR's commits
    And the model submits a "submit_hygiene_review" review
    When the handler reviews a "opened" event
    Then a review was posted
    And the posted review says "0 commit(s)."

  Scenario: Hygiene review does not re-review pushes
    Given the hygiene review handler posting as "bot"
    And "bot" reviewed an earlier commit and the push changes "app/payments.py"
    When the handler reviews a "synchronize" event
    Then the model was not called
    And no review was posted

  Scenario: Test review still posts when the repository tree can't be fetched
    Given the test review handler
    And the PR diff changes "app/payments.py"
    And GitHub fails to return the repository tree
    And the model submits a "submit_test_review" review
    When the handler reviews a "opened" event
    Then a review was posted
    And the test map counts 0 test files in the repository

  Scenario: Infra review notes when Semgrep is disabled
    Given the infra review handler with Semgrep disabled
    And the PR adds a "Dockerfile"
    And the model submits a "submit_infra_review" review
    When the handler reviews a "opened" event
    Then the posted review says "Semgrep: disabled."

  Scenario: Infra review falls back to built-in checks when Semgrep times out
    Given the infra review handler whose Semgrep scan times out
    And the PR adds a "Dockerfile"
    And the model submits a "submit_infra_review" review
    When the handler reviews a "opened" event
    Then the posted review says "Semgrep: did not run (TimeoutError); built-in checks + LLM only."

  Scenario: Infra review scans with the IaC rule packs by default
    Given the infra review handler built from default settings
    Then its Semgrep rule packs are "p/github-actions, p/dockerfile, p/terraform, p/kubernetes"
