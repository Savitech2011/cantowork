"""CantoWork — native Shopify connection (plan: reports/Shopify Store plan.md).

  client.py   calls to the website's Shopify gateway (website/api/shopify.js);
              the store's token stays on the gateway, never on this PC
  queries.py  the operation names the gateway runs (the GraphQL lives there)
  sync.py     pulls the store into the business it's linked to (Business
              Builder's own store), fills the revenue log from real orders,
              and answers report / find / product questions from that copy
"""
