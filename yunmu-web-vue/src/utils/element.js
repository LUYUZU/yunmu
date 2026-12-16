import Vue from 'vue'
import Button from 'element-ui/lib/button'
import Dialog from 'element-ui/lib/dialog'
import Form from 'element-ui/lib/form'
import FormItem from 'element-ui/lib/form-item'
import Option from 'element-ui/lib/option'
import Select from 'element-ui/lib/select'
import Table from 'element-ui/lib/table'
import TableColumn from 'element-ui/lib/table-column'
import Loading from 'element-ui/lib/loading'
import Message from 'element-ui/lib/message'
import MessageBox from 'element-ui/lib/message-box'
import 'element-ui/lib/theme-chalk/index.css'

for (const component of [Button, Dialog, Form, FormItem, Option, Select, Table, TableColumn]) {
  Vue.use(component)
}
Vue.use(Loading.directive)
Vue.prototype.$ELEMENT = { size: 'medium' }
Vue.prototype.$message = Message
Vue.prototype.$confirm = MessageBox.confirm
