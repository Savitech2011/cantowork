"""Operations the Shopify gateway runs for the app (website/api/_shopify_ops.js).

The app never sends GraphQL text: it names an operation and passes variables,
and the gateway checks them. Keep this list in step with the gateway's.
"""

SHOP_INFO = "ShopInfo"      # {}                                → shop name, domain, currency, timezone, plan
PRODUCTS = "Products"       # {first ≤250, after}               → products, newest-updated first, with variants
ORDERS = "Orders"           # {first ≤100, after, query}        → orders, newest first (read_orders = last 60 days)

# Phase 3: reads the writes need, then the writes (only after the owner's approval)
PRODUCT_GET = "ProductGet"              # {id}                          → one product with variants, SEO, media
INVENTORY_LEVEL = "InventoryLevel"      # {id: InventoryItem gid}       → stock per location
PUBLICATIONS = "Publications"           # {}                            → sales channels (Online Store, …)
FULFILLMENT_ORDERS = "FulfillmentOrders"  # {id: Order gid}             → what is left to ship
PRODUCT_UPDATE = "ProductUpdate"        # {id, title, descriptionHtml, seoTitle, seoDescription, status, tags, media}
PRODUCT_CREATE = "ProductCreate"        # {title, descriptionHtml, productType, vendor, tags, seo…, media} → always DRAFT
PRODUCT_ARCHIVE = "ProductArchive"      # {id}  undo of a product CantoWork created
VARIANTS_UPDATE = "VariantsUpdate"      # {productId, variants: [{id, price, compareAtPrice}]}
INVENTORY_SET = "InventorySet"          # {inventoryItemId, locationId, quantity, changeFromQuantity}
STAGED_UPLOAD = "StagedUpload"          # {filename, mimeType, fileSize} → where to upload a product image
PUBLISH = "Publish"                     # {id, publicationId}
UNPUBLISH = "Unpublish"                 # {id, publicationId}
DISCOUNT_CREATE = "DiscountCreate"      # {title, code, percentage | amount, startsAt, endsAt, usageLimit, oncePerCustomer}
DISCOUNT_DEACTIVATE = "DiscountDeactivate"  # {id}
FULFILLMENT_CREATE = "FulfillmentCreate"    # {fulfillmentOrderIds, trackingNumber, trackingCompany, trackingUrl, notifyCustomer}
FULFILLMENT_CANCEL = "FulfillmentCancel"    # {id}

# Phase 4: shoppers (name + email only)
CUSTOMERS = "Customers"                 # {first ≤250, after, query}    → customers with email + marketing consent
ORDER_LOOKUP = "OrderLookup"            # {first ≤10, query}            → orders with customer + tracking
ABANDONED_CHECKOUTS = "AbandonedCheckouts"  # {first ≤100, after, query} → abandoned checkouts

ALL = (SHOP_INFO, CUSTOMERS, ORDER_LOOKUP, ABANDONED_CHECKOUTS, PRODUCTS, ORDERS, PRODUCT_GET, INVENTORY_LEVEL, PUBLICATIONS, FULFILLMENT_ORDERS,
       PRODUCT_UPDATE, PRODUCT_CREATE, PRODUCT_ARCHIVE, VARIANTS_UPDATE, INVENTORY_SET, STAGED_UPLOAD,
       PUBLISH, UNPUBLISH, DISCOUNT_CREATE, DISCOUNT_DEACTIVATE, FULFILLMENT_CREATE, FULFILLMENT_CANCEL)

PAGE_PRODUCTS = 100
PAGE_ORDERS = 50
MAX_PRODUCT_PAGES = 20      # 2,000 products; bigger catalogues need bulk operations (later phase)
MAX_ORDER_PAGES = 40        # 2,000 orders in the window
ORDER_DAYS = 60             # what read_orders allows without read_all_orders
