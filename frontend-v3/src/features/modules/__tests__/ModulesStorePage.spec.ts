import {mount,flushPromises} from '@vue/test-utils'
import {createPinia} from 'pinia'
import {createRouter,createMemoryHistory} from 'vue-router'
import {ref} from 'vue'
import {it,expect,vi} from 'vitest'
import Page from '../ModulesStorePage.vue'
const m=vi.hoisted(()=>({update:vi.fn(async (_id: string)=>({ok:true})),list:vi.fn(),marketplace:vi.fn()}))
vi.mock('../api',()=>({modulesFeatureApi:m}))
vi.mock('@/lib/i18n',()=>({useAppLocale:()=>({locale:ref('en'),t:(k:string,p:any)=>k+(p?.count??'')})}))
vi.mock('@/api/client',()=>({peekApiCache:()=>null,errorMessage:String}))
vi.mock('@/composables',()=>({usePageRefresh:()=>{}}))
vi.mock('../useModuleLocalImport',()=>({useModuleLocalImport:()=>({importOpen:ref(false)})}))
vi.mock('@/stores/useToastStore',()=>({useToastStore:()=>({success:vi.fn(),error:vi.fn(),warning:vi.fn()})}))
it('submits only packs that can be updated',async()=>{
 const router=createRouter({history:createMemoryHistory(),routes:[{path:'/',component:{template:'<div/>'}},{path:'/m/:moduleId',name:'module-detail',component:{template:'<div/>'}}]})
 await router.push('/')
 const flags=[{id:'ok'},{id:'blocked',installable:false},{id:'old-core',needs_core_update:true,installable:false},{id:'verify',verification_error:'test',installable:false}]
 const packs=flags.map(item=>({name:item.id,description:'',installed:true,version:'2.0.0',installed_version:'1.0.0',latest_version:'2.0.0',update_available:true,...item}))
 m.list.mockResolvedValue({modules:packs.map(p=>({...p,version:'1.0.0'}))})
 m.marketplace.mockResolvedValue({modules:packs})
 const w=mount(Page,{shallow:true,global:{plugins:[createPinia(),router],stubs:{DfPageShell:{template:'<main><slot name="actions"/><slot/></main>'},DfButton:false,DfLoadingState:{template:'<div><slot/></div>'},ModuleInstalledGrid:false,RouterLink:false}}})
 await flushPromises()
 expect(w.get('[data-testid="module-updates-banner"]').text()).toContain('modUpdatesAvailableBanner1')
 expect(w.findAll('button').filter(x=>x.text().includes('modUpdateAll'))).toHaveLength(1)
 await w.get('[data-testid="module-updates-banner"] button').trigger('click')
 await flushPromises()
 const bulk=m.update.mock.calls.map(c=>c[0])
 m.update.mockClear()
 await w.findAll('button').find(b=>b.text().includes('modInstalledTab'))!.trigger('click')
 await flushPromises()
 const btns=w.findAll('[data-testid="module-installed-update-btn"]')
 expect(btns.filter(b=>b.attributes('disabled') === undefined)).toHaveLength(1)
 if (btns[1]) await btns[1].trigger('click')
 await flushPromises()
 expect(m.update).not.toHaveBeenCalled()
 w.unmount()
 expect(bulk).toEqual(['ok'])
})
