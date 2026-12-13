Feature: Dependency review supply-chain checks
  Changed packages are checked against their registry and OSV.dev. An outage of either is noted
  in the review instead of failing it.

  Scenario: Packages locked by a v1 package-lock.json are detected
    Given a v1 package-lock.json locking "left-pad" at "1.3.0"
    When the manifest is parsed
    Then it locks npm package "left-pad" at "1.3.0"

  Scenario: An unpinned requirement is checked at its latest release
    Given "requests" is added to "requirements.txt"
    And PyPI's latest "requests" release is "2.32.3"
    And OSV.dev has no advisories
    When the changed packages are scanned
    Then OSV.dev was asked about "requests" "2.32.3"
    And "requests" was checked at its "latest release (unpinned)"

  Scenario: A registry outage is noted and nothing unversioned is sent to OSV.dev
    Given "requests" is added to "requirements.txt"
    And PyPI is down
    And OSV.dev has no advisories
    When the changed packages are scanned
    Then the scan notes "Registry lookup failed for 1 package(s)."
    And OSV.dev was not queried

  Scenario: An OSV.dev outage is noted and registry checks still run
    Given "requests==2.19.0" is added to "requirements.txt"
    And PyPI's latest "requests" release is "2.32.3"
    And OSV.dev is down
    When the changed packages are scanned
    Then the scan notes "OSV.dev lookup failed (HTTPStatusError)."
    And "requests" was checked at its "exact pin"

  Scenario: An advisory whose details cannot be fetched is still reported
    Given "requests==2.19.0" is added to "requirements.txt"
    And PyPI's latest "requests" release is "2.32.3"
    And OSV.dev lists advisory "GHSA-test-0001" but its details are unavailable
    When the changed packages are scanned
    Then there is a "GHSA-test-0001" finding saying "No fixed version listed."

  Scenario: Go modules with capital letters are looked up by their escaped path
    Given Go module "github.com/Azure/go-autorest" "v1.0.0" is added to "go.mod"
    And the Go proxy says the module is gone
    And OSV.dev has no advisories
    When the changed packages are scanned
    Then the Go proxy was asked for "/github.com/!azure/go-autorest/@latest"
    And there is a "package-not-found" finding

  Scenario: A long PyPI license text falls back to the license classifier
    Given "flask==3.0.0" is added to "requirements.txt"
    And PyPI describes "flask" with a long license text and the classifier "License :: OSI Approved :: BSD License"
    And OSV.dev has no advisories
    When the changed packages are scanned
    Then "flask" is reported as licensed "BSD License"

  Scenario: An npm license object is reduced to its type
    Given npm package "left-pad" "1.3.0" is added to "package.json"
    And npm describes "left-pad" "1.3.0" with the license object type "MIT"
    And OSV.dev has no advisories
    When the changed packages are scanned
    Then "left-pad" is reported as licensed "MIT"

  Scenario: A manifest edit that changes no dependency is not reviewed
    Given the dependency review handler
    And the PR only edits a comment in "requirements.txt"
    When the handler reviews a "opened" event
    Then the model was not called
    And no review was posted
