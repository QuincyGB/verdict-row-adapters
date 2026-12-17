# Dify SDK wrapper — dify_plugin not installed/tested here; core.py is tested.
try:
 from dify_plugin import Tool
 from dify_plugin.entities.tool import ToolInvokeMessage
 from tools.core import call
 class CheckTool(Tool):
  def _invoke(self,params):
   yield self.create_json_message(call(params['resource_url'],self.runtime.credentials.get('payment_signature') or None))
except ImportError:
 CheckTool=None
