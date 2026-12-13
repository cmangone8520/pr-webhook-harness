Feature: Handler pipelines
  HANDLERS composes handlers: "(a,b)" runs a parallel group and "a>b" a sequence; groups nest.
  A failing step never stops its siblings, and every failure is reported.

  Background:
    Given test handlers "a, b, c"

  Scenario: A parallel group runs every child and reports each failure
    Given handler "a" fails
    And handler "c" fails
    When the pipeline "(a,b,c)" handles a "opened" event
    Then handlers "a, b, c" ran
    And the pipeline fails with "failed: a, c"

  Scenario: A parallel group only runs children that accept the event
    Given handler "a" only accepts "synchronize" events
    When the pipeline "(a,b)" handles a "opened" event
    Then handlers "b" ran
    And the pipeline succeeds

  Scenario: A group with no accepting child does not accept the event
    Given handler "a" only accepts "synchronize" events
    And handler "b" only accepts "synchronize" events
    When the pipeline "(a,b)" handles a "opened" event
    Then the pipeline does not accept the event
    And no handler ran

  Scenario: A sequence keeps going after a step fails
    Given handler "b" fails
    When the pipeline "a>b>c" handles a "opened" event
    Then handlers "a, b, c" ran
    And the pipeline fails with "failed: b"

  Scenario: A sequence skips steps that do not accept the event
    Given handler "b" only accepts "synchronize" events
    When the pipeline "a>b>c" handles a "opened" event
    Then handlers "a, c" ran
    And the pipeline succeeds

  Scenario: Shutting down a nested pipeline closes every handler once
    When the pipeline "(a,b)>c" is shut down
    Then handlers "a, b, c" were each closed once

  Scenario: The dispatcher isolates a failing nested pipeline
    Given handler "b" fails
    When the dispatcher runs the pipeline "(a,b)>c" for a "opened" event
    Then the dispatcher reports "(a,b)>c" failed with "failed: (a,b)"
    And handlers "a, b, c" ran
