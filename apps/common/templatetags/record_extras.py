from django import template

register = template.Library()


@register.filter
def get_attr(obj, attr_name):
    return getattr(obj, attr_name, "")


@register.filter
def display_attr(obj, attr_name):
    """Use Django's human-friendly choice label where the model provides one."""
    display_method = getattr(obj, f"get_{attr_name}_display", None)
    if callable(display_method):
        return display_method()
    return get_attr(obj, attr_name)
