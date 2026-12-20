# 6. Motion stack and reduced motion

Date: 2026-12-20 · Status: accepted

**Decision.** Lenis for smooth scroll (loaded when the browser is idle), GSAP ScrollTrigger for the tag scene
(loaded when the scene nears the viewport), Motion for result transitions (loaded with the first result). Only
transform and opacity are animated. A "Reduce motion" switch, remembered in local storage, and the system
setting both turn off smooth scrolling and scroll scenes. A script in `<head>` applies the choice before first
paint. **Consequences.** Text is always in the HTML; the scene's SVG is decorative and its steps are plain text.
