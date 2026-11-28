/**
 * The product's public name, from one config value (B48: Kith). Set
 * NEXT_PUBLIC_PRODUCT_NAME to change it everywhere.
 */
export const productName: string = process.env.NEXT_PUBLIC_PRODUCT_NAME || "Kith";

/** The public origin, for absolute links in page metadata and social cards. */
export const siteUrl: string = process.env.NEXT_PUBLIC_SITE_URL || "http://localhost:3100";

export const productTagline = "Your recruiter, working both sides of hiring.";
