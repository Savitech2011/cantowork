/*
 * CantoWork — the Shopify Admin GraphQL operations the gateway will run
 * (not a route: files starting with "_" aren't built as functions).
 *
 * The desktop app never sends GraphQL text. It names one of these
 * operations and passes variables; the gateway checks the variables and
 * runs the query with the store's token. Adding a capability therefore
 * means adding an operation here (and its name in core/shopify/queries.py).
 *
 * Phase 1 reads. Phase 3 adds writes (marked write: true): the desktop app
 * only runs one after the owner approved it in CantoWork (core/biz/approvals),
 * and it saves the old value first so the change can be undone. There is no
 * delete, refund, order cancel or theme write here at all. New products are
 * always created as drafts; discounts always have an end date.
 * Phase 4 adds shopper names and emails (protected customer data, level 2:
 * name + email only, never addresses or phone numbers) in Customers,
 * OrderLookup and AbandonedCheckouts. The gateway passes them to the owner's
 * app and keeps no copy; webhooks stay free of shopper fields.
 */
"use strict";

const int = (min, max, dflt) => (v) => {
  if (v === undefined || v === null) return dflt;
  const n = Number(v);
  if (!Number.isInteger(n) || n < min || n > max) throw new Error(`must be a whole number ${min}-${max}`);
  return n;
};
const str = (max, { optional = true } = {}) => (v) => {
  if (v === undefined || v === null || v === "") {
    if (optional) return undefined;
    throw new Error("is required");
  }
  if (typeof v !== "string" || v.length > max) throw new Error(`must be text up to ${max} characters`);
  return v;
};

const bool = (dflt) => (v) => {
  if (v === undefined || v === null) return dflt;
  if (typeof v !== "boolean") throw new Error("must be true or false");
  return v;
};
const gid = (type, { optional = false } = {}) => (v) => {
  if (v === undefined || v === null || v === "") {
    if (optional) return undefined;
    throw new Error("is required");
  }
  if (typeof v !== "string" || !new RegExp(`^gid://shopify/${type}/\\d{1,20}$`).test(v)) throw new Error(`must be a ${type} id`);
  return v;
};
const gids = (type, max) => (v) => {
  if (!Array.isArray(v) || !v.length || v.length > max) throw new Error(`must be a list of 1-${max} ${type} ids`);
  return v.map((x) => gid(type)(x));
};
const money = ({ optional = true } = {}) => (v) => {
  if (v === undefined || v === "") {
    if (optional) return undefined;
    throw new Error("is required");
  }
  if (v === null) return null;                               // clears a compare-at price
  const s = String(v);
  if (!/^\d{1,9}(\.\d{1,2})?$/.test(s)) throw new Error("must be an amount like 24.00");
  return s;
};
const oneOf = (list, dflt) => (v) => {
  if (v === undefined || v === null) return dflt;
  if (!list.includes(v)) throw new Error(`must be one of ${list.join(", ")}`);
  return v;
};
const iso = ({ optional = false } = {}) => (v) => {
  if (v === undefined || v === null || v === "") {
    if (optional) return undefined;
    throw new Error("is required");
  }
  if (typeof v !== "string" || Number.isNaN(Date.parse(v)) || v.length > 40) throw new Error("must be a date and time");
  return new Date(v).toISOString();
};
const tags = (v) => {
  if (v === undefined || v === null) return undefined;
  if (!Array.isArray(v) || v.length > 40 || v.some((x) => typeof x !== "string" || x.length > 60)) throw new Error("must be up to 40 short tags");
  return v;
};
const mediaList = (v) => {
  if (v === undefined || v === null) return undefined;
  if (!Array.isArray(v) || v.length > 10) throw new Error("must be up to 10 images");
  return v.map((m) => {
    const src = m && m.originalSource;
    if (typeof src !== "string" || !/^https:\/\/[^\s]{8,2000}$/.test(src)) throw new Error("image source must be an https link");
    const alt = m.alt === undefined ? "" : str(500)(m.alt) || "";
    return { originalSource: src, alt, mediaContentType: "IMAGE" };
  });
};

const OPS = {
  ShopInfo: {
    vars: {},
    query: `query ShopInfo {
  shop {
    name
    myshopifyDomain
    currencyCode
    ianaTimezone
    plan { partnerDevelopment shopifyPlus }
    primaryDomain { url }
  }
}`,
  },

  Products: {
    vars: { first: int(1, 250, 100), after: str(300) },
    query: `query Products($first: Int!, $after: String) {
  products(first: $first, after: $after, sortKey: UPDATED_AT, reverse: true) {
    pageInfo { hasNextPage endCursor }
    nodes {
      id
      title
      handle
      status
      productType
      vendor
      tags
      totalInventory
      tracksInventory
      createdAt
      updatedAt
      description(truncateAt: 400)
      seo { title description }
      onlineStoreUrl
      priceRangeV2 { minVariantPrice { amount currencyCode } maxVariantPrice { amount } }
      featuredMedia { preview { image { url altText } } }
      variants(first: 30) {
        nodes { id title sku price compareAtPrice inventoryQuantity inventoryItem { id tracked } }
      }
    }
  }
}`,
  },

  Orders: {
    vars: { first: int(1, 100, 50), after: str(300), query: str(200) },
    query: `query Orders($first: Int!, $after: String, $query: String) {
  orders(first: $first, after: $after, query: $query, sortKey: CREATED_AT, reverse: true) {
    pageInfo { hasNextPage endCursor }
    nodes {
      id
      name
      createdAt
      processedAt
      cancelledAt
      test
      displayFinancialStatus
      displayFulfillmentStatus
      currentSubtotalLineItemsQuantity
      totalPriceSet { shopMoney { amount currencyCode } }
      currentTotalPriceSet { shopMoney { amount currencyCode } }
      totalRefundedSet { shopMoney { amount } }
      lineItems(first: 20) {
        nodes { title variantTitle sku quantity product { id } originalUnitPriceSet { shopMoney { amount } } }
      }
    }
  }
}`,
  },

  /* ── Phase 4: shoppers (name + email only) ───────────────────────────── */
  Customers: {
    vars: { first: int(1, 250, 50), after: str(300), query: str(300) },
    query: `query Customers($first: Int!, $after: String, $query: String) {
  customers(first: $first, after: $after, query: $query, sortKey: UPDATED_AT, reverse: true) {
    pageInfo { hasNextPage endCursor }
    nodes {
      id displayName createdAt tags numberOfOrders
      defaultEmailAddress { emailAddress marketingState }
      amountSpent { amount currencyCode }
      lastOrder { id name createdAt }
    }
  }
}`,
  },

  OrderLookup: {
    vars: { first: int(1, 10, 5), query: str(300, { optional: false }) },
    query: `query OrderLookup($first: Int!, $query: String!) {
  orders(first: $first, query: $query, sortKey: CREATED_AT, reverse: true) {
    nodes {
      id name createdAt cancelledAt displayFinancialStatus displayFulfillmentStatus
      totalPriceSet { shopMoney { amount currencyCode } }
      customer { id displayName defaultEmailAddress { emailAddress } }
      lineItems(first: 10) { nodes { title variantTitle quantity } }
      fulfillments(first: 5) { status createdAt trackingInfo(first: 3) { number company url } }
    }
  }
}`,
  },

  AbandonedCheckouts: {
    vars: { first: int(1, 100, 50), after: str(300), query: str(300) },
    query: `query AbandonedCheckouts($first: Int!, $after: String, $query: String) {
  abandonedCheckouts(first: $first, after: $after, query: $query, sortKey: CREATED_AT, reverse: true) {
    pageInfo { hasNextPage endCursor }
    nodes {
      id name createdAt updatedAt completedAt abandonedCheckoutUrl
      totalPriceSet { shopMoney { amount currencyCode } }
      customer { id displayName defaultEmailAddress { emailAddress marketingState } }
      lineItems(first: 10) { nodes { title variantTitle quantity } }
    }
  }
}`,
  },

  /* ── Phase 3: reads that writes need ─────────────────────────────────── */
  ProductGet: {
    vars: { id: gid("Product") },
    query: `query ProductGet($id: ID!) {
  product(id: $id) {
    id title handle status descriptionHtml productType vendor tags updatedAt onlineStoreUrl
    seo { title description }
    resourcePublicationsCount { count }
    media(first: 10) { nodes { id alt mediaContentType preview { image { url } } } }
    variants(first: 30) {
      nodes { id title sku price compareAtPrice inventoryQuantity inventoryItem { id tracked } }
    }
  }
}`,
  },

  InventoryLevel: {
    vars: { id: gid("InventoryItem") },
    query: `query InventoryLevel($id: ID!) {
  inventoryItem(id: $id) {
    id tracked
    variant { id title product { id title } }
    inventoryLevels(first: 10) {
      nodes { location { id } quantities(names: ["available"]) { name quantity } }
    }
  }
}`,
  },

  Publications: {
    vars: {},
    query: `query Publications {
  publications(first: 20) { nodes { id name } }
}`,
  },

  FulfillmentOrders: {
    vars: { id: gid("Order") },
    query: `query FulfillmentOrders($id: ID!) {
  order(id: $id) {
    id name displayFulfillmentStatus cancelledAt
    fulfillmentOrders(first: 10) {
      nodes { id status requestStatus lineItems(first: 50) { nodes { id remainingQuantity } } }
    }
  }
}`,
  },

  /* ── Phase 3: writes (only after the owner's approval) ───────────────── */
  ProductUpdate: {
    write: true,
    vars: {
      id: gid("Product"), title: str(255), descriptionHtml: str(60000), seoTitle: str(70), seoDescription: str(320),
      status: oneOf(["ACTIVE", "DRAFT"]), tags: tags, media: mediaList,
    },
    shape: (v) => {
      const product = { id: v.id };
      if (v.title !== undefined) product.title = v.title;
      if (v.descriptionHtml !== undefined) product.descriptionHtml = v.descriptionHtml;
      if (v.status !== undefined) product.status = v.status;
      if (v.tags !== undefined) product.tags = v.tags;
      if (v.seoTitle !== undefined || v.seoDescription !== undefined) {
        product.seo = {};
        if (v.seoTitle !== undefined) product.seo.title = v.seoTitle;
        if (v.seoDescription !== undefined) product.seo.description = v.seoDescription;
      }
      return v.media ? { product, media: v.media } : { product };
    },
    query: `mutation ProductUpdate($product: ProductUpdateInput!, $media: [CreateMediaInput!]) {
  productUpdate(product: $product, media: $media) {
    product { id title status updatedAt seo { title description } }
    userErrors { field message }
  }
}`,
  },

  ProductCreate: {
    write: true,
    vars: {
      title: str(255, { optional: false }), descriptionHtml: str(60000), productType: str(255), vendor: str(255),
      tags: tags, seoTitle: str(70), seoDescription: str(320), media: mediaList,
    },
    shape: (v) => {
      const product = { title: v.title, status: "DRAFT" };            // never published straight away
      for (const k of ["descriptionHtml", "productType", "vendor", "tags"]) if (v[k] !== undefined) product[k] = v[k];
      if (v.seoTitle || v.seoDescription) product.seo = { title: v.seoTitle, description: v.seoDescription };
      return v.media ? { product, media: v.media } : { product };
    },
    query: `mutation ProductCreate($product: ProductCreateInput!, $media: [CreateMediaInput!]) {
  productCreate(product: $product, media: $media) {
    product { id title handle status variants(first: 1) { nodes { id price inventoryItem { id } } } }
    userErrors { field message }
  }
}`,
  },

  ProductArchive: {
    // only used to undo a product CantoWork created as a draft (never on the owner's products)
    write: true,
    vars: { id: gid("Product") },
    shape: (v) => ({ product: { id: v.id, status: "ARCHIVED" } }),
    query: `mutation ProductArchive($product: ProductUpdateInput!) {
  productUpdate(product: $product) { product { id status } userErrors { field message } }
}`,
  },

  VariantsUpdate: {
    write: true,
    vars: {
      productId: gid("Product"),
      variants: (v) => {
        if (!Array.isArray(v) || !v.length || v.length > 30) throw new Error("must be a list of 1-30 variants");
        return v.map((x) => {
          const out = { id: gid("ProductVariant")(x && x.id) };
          const p = money()(x.price);
          const c = money()(x.compareAtPrice);
          if (p !== undefined) out.price = p;
          if (c !== undefined) out.compareAtPrice = c;
          if (out.price === undefined && out.compareAtPrice === undefined) throw new Error("each variant needs a price or compare-at price");
          return out;
        });
      },
    },
    query: `mutation VariantsUpdate($productId: ID!, $variants: [ProductVariantsBulkInput!]!) {
  productVariantsBulkUpdate(productId: $productId, variants: $variants) {
    productVariants { id price compareAtPrice }
    userErrors { field message }
  }
}`,
  },

  InventorySet: {
    write: true,
    vars: {
      inventoryItemId: gid("InventoryItem"), locationId: gid("Location"),
      quantity: int(0, 1000000), changeFromQuantity: int(-1000000, 1000000),
    },
    // Shopify requires an idempotency key on stock changes (2026-10); a fresh one per approved change
    shape: (v) => ({ key: require("crypto").randomUUID(), input: { name: "available", reason: "correction", quantities: [{
      inventoryItemId: v.inventoryItemId, locationId: v.locationId, quantity: v.quantity,
      changeFromQuantity: v.changeFromQuantity }] } }),
    query: `mutation InventorySet($input: InventorySetQuantitiesInput!, $key: String!) {
  inventorySetQuantities(input: $input) @idempotent(key: $key) {
    inventoryAdjustmentGroup { reason changes { name delta } }
    userErrors { field message code }
  }
}`,
  },

  StagedUpload: {
    write: true,
    vars: { filename: str(200, { optional: false }), mimeType: oneOf(["image/png", "image/jpeg", "image/webp"], "image/png"),
      fileSize: int(1, 20 * 1024 * 1024) },
    shape: (v) => ({ input: [{ resource: "IMAGE", filename: v.filename, mimeType: v.mimeType, httpMethod: "POST",
      fileSize: String(v.fileSize) }] }),
    query: `mutation StagedUpload($input: [StagedUploadInput!]!) {
  stagedUploadsCreate(input: $input) {
    stagedTargets { url resourceUrl parameters { name value } }
    userErrors { field message }
  }
}`,
  },

  Publish: {
    write: true,
    vars: { id: gid("Product"), publicationId: gid("Publication") },
    shape: (v) => ({ id: v.id, input: [{ publicationId: v.publicationId }] }),
    query: `mutation Publish($id: ID!, $input: [PublicationInput!]!) {
  publishablePublish(id: $id, input: $input) { userErrors { field message } }
}`,
  },

  Unpublish: {
    write: true,
    vars: { id: gid("Product"), publicationId: gid("Publication") },
    shape: (v) => ({ id: v.id, input: [{ publicationId: v.publicationId }] }),
    query: `mutation Unpublish($id: ID!, $input: [PublicationInput!]!) {
  publishableUnpublish(id: $id, input: $input) { userErrors { field message } }
}`,
  },

  DiscountCreate: {
    write: true,
    vars: {
      title: str(255, { optional: false }),
      code: (v) => {
        if (typeof v !== "string" || !/^[A-Za-z0-9_-]{3,40}$/.test(v)) throw new Error("must be 3-40 letters, digits, - or _");
        return v.toUpperCase();
      },
      percentage: (v) => {
        if (v === undefined || v === null) return undefined;
        const n = Number(v);
        if (!(n > 0 && n <= 90)) throw new Error("must be between 1 and 90");
        return n;
      },
      amount: money(),
      startsAt: iso(), endsAt: iso(),
      usageLimit: int(1, 100000), oncePerCustomer: bool(true),
    },
    shape: (v) => {
      if ((v.percentage === undefined) === (v.amount === undefined)) throw new Error("DiscountCreate: give either percentage or amount.");
      if (Date.parse(v.endsAt) <= Date.parse(v.startsAt)) throw new Error("DiscountCreate: endsAt must be after startsAt.");
      if (Date.parse(v.endsAt) - Date.parse(v.startsAt) > 92 * 86400000) throw new Error("DiscountCreate: a discount can run at most 92 days.");
      const value = v.percentage !== undefined ? { percentage: v.percentage / 100 }
        : { discountAmount: { amount: v.amount, appliesOnEachItem: false } };
      const d = {
        title: v.title, code: v.code, startsAt: v.startsAt, endsAt: v.endsAt,
        context: { all: "ALL" },
        customerGets: { value, items: { all: true } },
        appliesOncePerCustomer: v.oncePerCustomer,
      };
      if (v.usageLimit) d.usageLimit = v.usageLimit;
      return { basicCodeDiscount: d };
    },
    query: `mutation DiscountCreate($basicCodeDiscount: DiscountCodeBasicInput!) {
  discountCodeBasicCreate(basicCodeDiscount: $basicCodeDiscount) {
    codeDiscountNode { id codeDiscount { ... on DiscountCodeBasic { title status startsAt endsAt } } }
    userErrors { field message code }
  }
}`,
  },

  DiscountDeactivate: {
    write: true,
    vars: { id: gid("DiscountCodeNode") },
    query: `mutation DiscountDeactivate($id: ID!) {
  discountCodeDeactivate(id: $id) {
    codeDiscountNode { id codeDiscount { ... on DiscountCodeBasic { status } } }
    userErrors { field message }
  }
}`,
  },

  FulfillmentCreate: {
    write: true,
    vars: {
      fulfillmentOrderIds: gids("FulfillmentOrder", 10), trackingNumber: str(100), trackingCompany: str(100),
      trackingUrl: (v) => {
        if (v === undefined || v === null || v === "") return undefined;
        if (typeof v !== "string" || !/^https:\/\/[^\s]{4,500}$/.test(v)) throw new Error("must be an https link");
        return v;
      },
      notifyCustomer: bool(false),
    },
    shape: (v) => {
      const f = { lineItemsByFulfillmentOrder: v.fulfillmentOrderIds.map((id) => ({ fulfillmentOrderId: id })),
        notifyCustomer: v.notifyCustomer };
      if (v.trackingNumber || v.trackingUrl) {
        f.trackingInfo = {};
        if (v.trackingNumber) f.trackingInfo.number = v.trackingNumber;
        if (v.trackingCompany) f.trackingInfo.company = v.trackingCompany;
        if (v.trackingUrl) f.trackingInfo.url = v.trackingUrl;
      }
      return { fulfillment: f };
    },
    query: `mutation FulfillmentCreate($fulfillment: FulfillmentInput!) {
  fulfillmentCreate(fulfillment: $fulfillment) {
    fulfillment { id status trackingInfo { number company url } }
    userErrors { field message }
  }
}`,
  },

  FulfillmentCancel: {
    write: true,
    vars: { id: gid("Fulfillment") },
    query: `mutation FulfillmentCancel($id: ID!) {
  fulfillmentCancel(id: $id) { fulfillment { id status } userErrors { field message } }
}`,
  },
};

/* → { query, variables } or throws Error with a message for the app */
function build(name, given) {
  const op = Object.prototype.hasOwnProperty.call(OPS, name) ? OPS[name] : null;
  if (!op) throw new Error(`Unknown operation "${String(name).slice(0, 40)}".`);
  const input = given && typeof given === "object" && !Array.isArray(given) ? given : {};
  for (const k of Object.keys(input)) {
    if (!op.vars[k]) throw new Error(`${name} doesn't take "${k.slice(0, 40)}".`);
  }
  const variables = {};
  for (const [k, check] of Object.entries(op.vars)) {
    try {
      const v = check(input[k]);
      if (v !== undefined) variables[k] = v;
    } catch (e) {
      throw new Error(`${name}: ${k} ${e.message}.`);
    }
  }
  return { query: op.query, variables: op.shape ? op.shape(variables) : variables, write: !!op.write };
}

module.exports = { OPS, build };
