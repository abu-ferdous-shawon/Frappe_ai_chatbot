"""Frappe's Redis cache, shared by every worker. v15 exposes it as a function, v16 as an object."""


def get_cache():
    import frappe
    cache = frappe.cache
    return cache() if callable(cache) else cache
