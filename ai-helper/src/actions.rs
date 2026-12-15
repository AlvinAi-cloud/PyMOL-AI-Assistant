// Request options for the app's one local, validated tool. No hosted tools.
use serde_json::{json, Value};
pub fn configure(provider: &str, body: &mut Value, options: &Value) -> Result<(), String> {
    if options.is_null() { return Ok(()); }
    let tool = &options["tool"];
    if tool["name"] != "pymol_actions" || tool["type"] != "function"
        || tool["strict"] != true || !tool["parameters"].is_object() {
        return Err("Invalid PyMOL action schema.".into());
    }
    let history = options["history"].as_array().ok_or("Invalid tool history.")?;
    if history.len() > 96 || options.to_string().len() > 1_500_000 {
        return Err("The tool history is full. Start another turn to continue.".into());
    }
    let final_step = options["final"] == true;
    body["parallel_tool_calls"] = json!(false);
    body["tool_choice"] = json!(if final_step {"none"} else {"auto"});
    match provider {
        "openai" | "chatgpt" => {
            // Responses are stateless. Return opaque reasoning items along
            // with the function call for replay on this turn only.
            body["include"] = json!(["reasoning.encrypted_content"]);
            body["tools"] = json!([tool]);
            let mut items = history.clone();
            if let Some(text) = body["input"].as_str() {
                items.push(json!({"role":"user", "content":text}));
            } else {
                items.extend(body["input"].as_array().ok_or("Missing input.")?.iter().cloned());
            }
            body["input"] = Value::Array(items);
        }
        "compatible" => {
            let mut function = tool.clone();
            function.as_object_mut().unwrap().remove("type");
            body["tools"] = json!([{"type":"function","function":function}]);
            let messages = body["messages"].as_array_mut().ok_or("Missing messages.")?;
            messages.splice(1..1,history.iter().cloned());
        }
        _ => return Err("Use the portable action format for this provider.".into()),
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    fn options() -> Value {
        json!({"tool":{"type":"function","name":"pymol_actions","parameters":{"type":"object"},"strict":true},
            "history":[{"type":"reasoning","encrypted_content":"synthetic"},
            {"type":"function_call","call_id":"id1","name":"pymol_actions","arguments":"{}"},
            {"type":"function_call_output","call_id":"id1","output":"ok"}],"final":true})
    }
    #[test]
    fn appends_new_input_after_reasoning_and_paired_calls() {
        let mut body=json!({"input":"prompt","store":false});
        configure("openai",&mut body,&options()).unwrap();
        assert_eq!(body["tools"][0]["strict"],true);
        assert_eq!(body["include"][0], "reasoning.encrypted_content");
        assert_eq!(body["input"][0]["encrypted_content"],"synthetic");
        assert_eq!(body["input"][2]["call_id"],"id1");
        assert_eq!(body["input"][3]["content"],"prompt");
        assert_eq!(body["tool_choice"],"none");
        assert_eq!(body["store"],false);
        let mut v=options();
        v["tool"]["type"]=json!("other");
        assert!(configure("openai",&mut body,&v).is_err());
    }
    #[test]
    fn ordinary_text_does_not_receive_tool_settings() {
        let mut body=json!({"input":"test","store":false});
        let before=body.clone();
        configure("openai",&mut body,&Value::Null).unwrap();
        assert_eq!(body,before);
    }
    #[test]
    fn compatible_nested_function() {
        let mut body=json!({"messages":[{"role":"system"},{"role":"user"}]});
        let mut v=options();
        v["history"]=json!([]);
        configure("compatible",&mut body,&v).unwrap();
        assert_eq!(body["tools"][0]["function"]["name"],"pymol_actions");
        assert!(body["tools"][0]["function"]["type"].is_null());
    }
}
