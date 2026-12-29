export const state = () => ({})

export const actions = {
  async nuxtServerInit({ commit }, { $axios, req }) {
    if (!req || !req.headers.cookie || !req.headers.cookie.includes('session=')) return

    const user = await $axios.$get('/users/@me').catch(() => null)
    if (user) commit('user/set', user)
  },
}
