Feature: Review agent tool loop
  The OpenAI agent may read files before it calls its submit tool. Bad model output is answered
  or dropped, never fatal; an agent that never submits fails loudly.

  Scenario: The model answers in prose before submitting
    Given the model replies in prose first
    And the model then submits a review with summary "LGTM"
    When the agent reviews the PR
    Then the review summary is "LGTM"
    And the agent told the model "Call submit_review now."

  Scenario: Unknown tools and malformed arguments are answered, not fatal
    Given the model first calls the tool "rm_rf" with arguments "not json"
    And the model then submits a review with summary "done"
    When the agent reviews the PR
    Then the agent answered the tool call with "Unknown tool 'rm_rf'."
    And the review summary is "done"

  Scenario: An agent that never submits fails the review
    Given the agent may take 2 turns
    And the model always replies in prose
    When the agent reviews the PR
    Then the review fails with "agent did not submit a review"

  Scenario: Malformed findings are dropped and valid ones kept
    Given the model submits these findings
      | path   | line | body      |
      | app.py | 3    | Valid.    |
      | app.py |      | No line.  |
      | app.py | abc  | Bad line. |
    When the agent reviews the PR
    Then the review has 1 finding, on "app.py" line 3

  Scenario: Submit arguments that are not a JSON object yield an empty review
    Given the model submits the raw arguments "[1, 2]"
    When the agent reviews the PR
    Then the review summary is empty
    And the review has no findings
