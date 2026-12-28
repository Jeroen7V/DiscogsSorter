# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Current Discogs header authentication and identifying User-Agent
- Complete collection pagination with 100 items per page
- Local request throttling and Retry-After handling for HTTP 429
- Sortable HTML columns and CSV columns for all collection fields
- Offline tests for API requests, parsing, routes, and CSV export
- Server-provided DISCOGS_TOKEN configuration for single-user deployments
- Required data attribution linked to the source Discogs collection

### Changed

- Submit credentials by POST instead of query strings and stop reflecting tokens
- Generate CSV responses in memory instead of using a shared temporary file
- Handle Discogs errors, malformed responses, missing optional values, and request timeouts
- Use maintained Python dependencies and a non-root container
- Make template and static paths independent of the working directory

### Security

- Prevent caching of private collection responses
- Add nosniff and no-referrer response headers
- Remove credentials from Discogs request URLs and application URLs

## [1.1.1] - 2021-12-28

### Added

- type filter
- genre filter
- favicon
- select all switches

### Changed

- update naming variables
- reduced looping
- changelog formatting
- python formatting

### Removed

- unused code cleanup
- unnecessary ifs

## [1.1.0] - 2021-12-27

### Added

- artist string check
- folder filter
- sort items on load

### Changed

- migrate to list.js
- upgrade bootstrap & jquery
- change filter buttons to checkboxes
- simplify format collection
- improve javascript

## [1.0.2] - 2021-09-15

### Added

- Add option to run behind reverse proxy
- Listen to all IPs
- Add release type
- Github actions build
- Add folder

### Changed

- Get speed and format without custom fields

### Removed

- Drone build

## [1.0.1] - 2020-06-21

### Added

- Drone build pipeline

## [1.0.0] - 2020-06-14

- Initial Release
