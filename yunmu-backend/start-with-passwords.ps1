# Local startup. The dev profile initializes the shared account automatically.
Push-Location $PSScriptRoot
try {
    mvn spring-boot:run
} finally {
    Pop-Location
}
