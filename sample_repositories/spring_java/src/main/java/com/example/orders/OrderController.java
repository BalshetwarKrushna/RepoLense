package com.example.orders;

import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api/orders")
public class OrderController {
    @GetMapping("/{id}")
    public Order getOrder(@PathVariable("id") Long id) {
        return new Order();
    }

    @PostMapping
    public Order create(@RequestBody OrderRequest body) {
        return new Order();
    }
}
