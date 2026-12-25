/**
 * How the paid service works today. The privacy policy is written from these values, so change them
 * here first, publish the site, and only then change how files are really handled.
 */

/**
 * True when picture descriptions are drafted with the Claude API. deploy/pc.ps1 refuses to start the
 * engine with an API key while this is false, so the policy can't say one thing and the engine do another.
 */
export const AI_DRAFTS: boolean = false;
