<template>
  <span class="ym-brand">
    <img src="/yunmu-mark.svg" alt="" width="42" height="42" />
    <span><strong>云牧智感</strong><small>{{ caption }}</small></span>
  </span>
</template>
<script>
export default { props: { caption: { type: String, default: 'YUNMU INTELLIGENCE' } } }
</script>
