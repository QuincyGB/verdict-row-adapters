try:
 from dify_plugin import ToolProvider
 class VerdictRowProvider(ToolProvider):
  def _validate_credentials(self,credentials): pass  # no key required; unpaid is valid
except ImportError:
 VerdictRowProvider=None
