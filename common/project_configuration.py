"""Explicit workflow backend selection and production activation boundary."""
import re


def backend(config, *, production=False):
    value=config.get('backend')
    if value not in ('supabase','r2'):raise ValueError('Unknown project backend')
    if value=='r2':
        namespace=config.get('namespace','')
        if not re.fullmatch(r'project/v1(?:/probes/[0-9]+)?',namespace):
            raise ValueError('Invalid project runtime namespace')
        if production and namespace!='project/v1':
            raise RuntimeError('Production workflows require the production project namespace')
        if namespace=='project/v1' and config.get('production_activation')!='approved':
            raise RuntimeError('Project R2 production activation is blocked pending completed cutover gates')
    return value
