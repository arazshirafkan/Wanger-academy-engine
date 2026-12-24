# Templates and Configurable Workflows

Phase 21 adds reusable project patterns without changing the existing v21
project schema or rewriting existing project records.

## Template catalogue

The built-in catalogue contains three immutable templates:

- **Architecture documentary:** context, design intent, site and climate,
  materials, spatial organization, structure, construction details, critique,
  and source credits.
- **Civil-engineering documentary:** brief, site/geotechnical context, design
  criteria, infrastructure systems, construction, materials, performance,
  maintenance, and technical caveats.
- **Educational explainer:** objectives, prerequisites, core concept, guided
  explanation, worked example, misconceptions, recap, and further reading.

Each template includes an ordered list of document section titles, workflow
stages, and suggested channel settings. Built-ins are read-only. Workspace
owners and admins can create custom templates; custom entries are isolated by
workspace and validated before persistence.

## Applying templates and document creation

Applying a template stores a snapshot on the selected project. It does not
rewrite project metadata, existing documents, or production assets. A project
can then create a content document whose sections are populated from the
template's outline. Section bodies start empty for the author to complete.

Reapplying a template replaces the project's current template snapshot,
channel settings, workflow stage list, and stage progress. The web interface
requires explicit confirmation because this resets the current workflow state.

## Configurable workflows

Workflow stage keys are stable slugs, titles are bounded, and each project
stores an ordered stage list with one of four states: pending, in progress,
complete, or blocked. A stage cannot start or complete until all earlier stages
are complete. A completed later stage must be reopened before an earlier stage
can be reset. These are project workflow gates, not substitutes for the
existing task/dependency/blocker engine or human approval records.

Custom workflow structures are authored as custom templates and then applied
to projects. The current interface supports changing stage state; editing the
stage structure after application is done by creating/applying a revised
template.

## Channel settings

Settings are project-specific and include supported keys for platform,
channel name, language, audience, tone, target duration, publishing cadence,
default visibility, and branding notes. Values are bounded and validated.
Visibility defaults to private. These are planning defaults only; they do not
publish content or change any external channel.

## Persistence, authorization, and limitations

The template catalogue and project configuration use a dedicated
`.templates.sqlite3` sidecar next to the domain database. This avoids a
schema-v22 migration and leaves schema v21 intact. Workspace IDs are stored
with custom templates and project configuration. Project API routes pass
through the existing authenticated middleware, which checks workspace
membership and project ownership before handlers execute. Custom template
creation additionally requires the workspace management capability.

The sidecar is local to the application installation. A future hosted,
multi-instance deployment must include it in backup/restore, encryption,
tenant-isolation, and migration procedures. No live YouTube OAuth, upload,
publication, or analytics integration is implied by channel settings.
