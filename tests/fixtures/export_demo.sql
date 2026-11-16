SELECT json_build_object(
  'profiles', (SELECT json_agg(json_build_object('user_id', user_id, 'data', data) ORDER BY user_id) FROM user_profiles WHERE user_id IN ('demo_xiaoming','demo_xiaohong','demo_xiaowang','demo_glp1','demo_recomp','demo_sleep_stress','demo_cgm')),
  'events', (SELECT json_agg(json_build_object('event_id', event_id,'user_id',user_id,'event_type',event_type,'event_time',event_time,'source',source,'payload',payload,'confidence',confidence,'warnings',warnings,'created_at',created_at) ORDER BY user_id, event_time) FROM health_events WHERE user_id IN ('demo_xiaoming','demo_xiaohong','demo_xiaowang','demo_glp1','demo_recomp','demo_sleep_stress','demo_cgm'))
)::text;
