export const ONBOARDING_PROFILE_KEY = "delphi_onboarding_profile";

export const SITUATION_OPTIONS = [
  "Networking",
  "Small talk",
  "Introducing yourself",
  "Cold outreach",
  "Following up after a first meeting",
  "Asking for help",
  "Asking for a raise or promotion",
  "Negotiating an offer",
  "Setting up a mentorship",
  "Disagreeing with your manager",
  "Giving feedback",
  "Conflict with a coworker",
  "Saying “no”",
  "Speaking up in meetings",
] as const;

export const ROLE_OPTIONS = [
  "Nurse",
  "Resident doctors",
  "Researchers",
  "Data analysts",
  "Consultant",
  "Freelancers",
  "Software engineers",
] as const;

export type OnboardingProfile = {
  situations: string[];
  role: string;
  otherRole: string;
};

export function readOnboardingProfile(): OnboardingProfile {
  if (typeof window === "undefined") return { situations: [], role: "", otherRole: "" };
  try {
    const raw = window.localStorage.getItem(ONBOARDING_PROFILE_KEY);
    if (!raw) return { situations: [], role: "", otherRole: "" };
    const parsed = JSON.parse(raw) as Partial<OnboardingProfile>;
    return {
      situations: Array.isArray(parsed.situations)
        ? parsed.situations.filter((s): s is string => typeof s === "string")
        : [],
      role: typeof parsed.role === "string" ? parsed.role : "",
      otherRole: typeof parsed.otherRole === "string" ? parsed.otherRole : "",
    };
  } catch {
    return { situations: [], role: "", otherRole: "" };
  }
}

export function writeOnboardingProfile(profile: OnboardingProfile) {
  window.localStorage.setItem(ONBOARDING_PROFILE_KEY, JSON.stringify(profile));
}

export function toOnboardingProfilePayload(profile: OnboardingProfile) {
  return {
    situations: profile.situations,
    role: profile.role,
    other_role: profile.otherRole,
  };
}

export function onboardingRoleLabel(profile: OnboardingProfile) {
  return profile.role === "Other"
    ? profile.otherRole.trim() || "Other"
    : profile.role;
}
